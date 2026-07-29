import os

from langgraph.graph import StateGraph, START, END
from schema import EngineState, ResearchNotes
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Provider factory — the single seam where the cognitive layer's model is
# chosen. Architectural Rule #4 (model-agnostic) is enforced here: swapping
# Sarvam for Gemini, a fine-tuned checkpoint, or an on-prem open-weights model
# is a config change, not a code change. The graph below never knows which
# model it is talking to.
#
# Sarvam is served over an OpenAI-compatible endpoint, so it is driven through
# LangChain's ChatOpenAI with a Sarvam base_url — no Sarvam-specific SDK, and
# no new compiled dependency (openai/tiktoken are already vetted under SAC).
# ---------------------------------------------------------------------------

# Sensible default model per provider, used when LLM_MODEL is left unset.
_DEFAULT_MODELS = {"sarvam": "sarvam-30b", "gemini": "gemini-flash-latest"}

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "sarvam")
LLM_MODEL = os.getenv("LLM_MODEL") or _DEFAULT_MODELS.get(LLM_PROVIDER, "")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))

# Sarvam's sovereign inference endpoint (OpenAI wire-compatible).
SARVAM_BASE_URL = os.getenv("SARVAM_BASE_URL", "https://api.sarvam.ai/v1")


def get_llm():
    """Return a chat model for the configured provider."""
    if LLM_PROVIDER == "sarvam":
        from langchain_openai import ChatOpenAI

        api_key = os.getenv("SARVAM_API_KEY")
        if not api_key:
            raise ValueError(
                "SARVAM_API_KEY is not set. Add it to the project .env "
                "(get one at https://dashboard.sarvam.ai)."
            )
        return ChatOpenAI(
            model=LLM_MODEL,
            temperature=LLM_TEMPERATURE,
            api_key=api_key,
            base_url=SARVAM_BASE_URL,
        )

    # if LLM_PROVIDER == "gemini":
    #     # Kept as a fallback provider / demo parachute.
    #     from langchain_google_genai import ChatGoogleGenerativeAI

    #     return ChatGoogleGenerativeAI(model=LLM_MODEL, temperature=LLM_TEMPERATURE)

    raise ValueError(
        f"Unsupported LLM_PROVIDER {LLM_PROVIDER!r}. Set it in the project .env "
        "to 'sarvam' or 'gemini'."
    )


llm = get_llm()


# Node 1: Step 3 — Intelligent Research
def research_node(state: EngineState) -> dict:
    article = state["article"]
    user_query = state.get("user_query", "")

    # Force the LLM to output according to the strict ResearchNotes structure.
    # method="function_calling" (tool calling) is the most portable structured-
    # output path across providers — it works identically on Sarvam's
    # OpenAI-compatible endpoint and on Gemini, so switching providers needs no
    # change here. (If a provider ever needs native JSON-schema mode instead,
    # that is the only line to revisit.)
    structured_llm = llm.with_structured_output(ResearchNotes, method="function_calling")

    # Domain-agnostic prompt. The engine adapts to whatever the user asked —
    # nothing here is hardcoded to any subject. The user's request is passed in
    # so the research stays anchored to what they actually want to learn.
    prompt = f"""
    You are an elite intelligence researcher. Do not summarize the article.
    Read between the lines to uncover context, implicit impacts, and underlying
    trends that bear on the user's request.

    User's request: "{user_query}"

    Article Title: {article.title}
    Source: {article.source}
    Content: {article.content}
    """

    # This line is the actual call OUT to the Sarvam LLM over the internet. It
    # sends the prompt and gets structured notes back (or None if the model
    # didn't answer in the required format — the analysis stage handles that).
    notes = structured_llm.invoke(prompt)
    return {"research_notes": notes}

# Node 2: Step 4 — Meaningful Analysis
def analysis_node(state: EngineState) -> dict:
    article = state["article"]
    notes = state["research_notes"]
    user_query = state.get("user_query", "")

    # research_node can hand back None when the model doesn't return a valid
    # structured tool call for a given article. Degrade gracefully: the analyst
    # can still write a brief from the raw source rather than crashing the run.
    if notes is not None:
        insights = (
            f"Trends: {notes.identified_trends}\n"
            f"    Institutions: {notes.involved_institutions}\n"
            f"    Policy Context: {notes.policy_implications}\n"
            f"    Hidden Links: {notes.hidden_relationships}"
        )
    else:
        insights = "(No structured notes were extracted for this source — reason from the raw data below.)"

    # The brief must answer the user's actual question — including forward-looking
    # "what happens next" requests — rather than a fixed template topic.
    prompt = f"""
    You are a senior strategic analyst. Synthesize the raw news and the research
    notes into a focused intelligence brief that directly addresses the request.

    User's request: "{user_query}"

    Cover explicitly:
    1. What actually happened
    2. Why it matters
    3. Likely next steps and future strategic implications
    4. Recurring patterns or hidden connections worth watching

    Raw Data:
    Title: {article.title}
    Content: {article.content}

    Research Insights:
    {insights}

    Format the output cleanly in Markdown with bold headers. Do NOT fabricate
    dates, recipients, memo letterheads, or any specifics not grounded in the
    provided content — rely only on what the sources actually say.
    """

    # Second call OUT to the LLM: sends the prompt and gets back the finished,
    # human-readable brief (Markdown text). response.content is that text.
    response = llm.invoke(prompt)
    return {"final_analysis": response.content}

# Wiring the two stages into a graph (this is the "LangGraph brain").
# Think of it as a flowchart: START -> research -> analysis -> END.
workflow = StateGraph(EngineState)

# The two stages (nodes) defined above.
workflow.add_node("intelligent_research", research_node)
workflow.add_node("insight_analysis", analysis_node)

# The order they run in. It's a straight line today, but LangGraph is used
# (instead of plain function calls) precisely so this can later loop back —
# e.g. analysis asking research a follow-up — which is the path to a real agent.
workflow.add_edge(START, "intelligent_research")           # start at research
workflow.add_edge("intelligent_research", "insight_analysis")  # then analysis
workflow.add_edge("insight_analysis", END)                 # then finish

# `research_engine` is what api.py calls with .invoke() for each article.
research_engine = workflow.compile()