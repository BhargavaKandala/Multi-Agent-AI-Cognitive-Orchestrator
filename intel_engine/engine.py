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

    if LLM_PROVIDER == "gemini":
        # Kept as a fallback provider / demo parachute.
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(model=LLM_MODEL, temperature=LLM_TEMPERATURE)

    raise ValueError(
        f"Unsupported LLM_PROVIDER {LLM_PROVIDER!r}. Set it in the project .env "
        "to 'sarvam' or 'gemini'."
    )


llm = get_llm()

def _as_text(content):
    """Normalize an LLM message's content to a plain string.

    Newer Gemini models return content as a list of typed blocks
    (e.g. [{'type': 'text', 'text': '...'}]) rather than a bare string.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                parts.append(block.get("text", ""))
        return "".join(parts)
    return str(content)

# Node 1: Step 3 — Intelligent Research
def research_node(state: EngineState) -> dict:
    article = state["article"]
    
    # Force the LLM to output according to the strict ResearchNotes structure.
    # method="function_calling" (tool calling) is the most portable structured-
    # output path across providers — it works identically on Sarvam's
    # OpenAI-compatible endpoint and on Gemini, so switching providers needs no
    # change here. (If a provider ever needs native JSON-schema mode instead,
    # that is the only line to revisit.)
    structured_llm = llm.with_structured_output(ResearchNotes, method="function_calling")
    
    prompt = f"""
    You are an elite AI Educational Researcher. Do not summarize the following article. Instead, read deep between the lines to uncover context, implicit impacts, and underlying trends.
    
    Article Title: {article.title}
    Source: {article.source}
    Content: {article.content}
    """
    
    notes = structured_llm.invoke(prompt)
    return {"research_notes": notes}

# Node 2: Step 4 — Meaningful Analysis
def analysis_node(state: EngineState) -> dict:
    article = state["article"]
    notes = state["research_notes"]
    
#Analysis can be open,,,
    
    prompt = f"""
    You are a Senior Strategic AI Analyst. Synthesize the provided raw news and the deep research notes to generate a high-level actionable intelligence brief.
    
    Focus explicitly on explaining:
    1. What actually happened
    2. Why it matters critically
    3. Future strategic implications and recurring patterns
    
    Raw Data:
    Title: {article.title}
    Content: {article.content}
    
    Research Insights:
    Trends: {notes.identified_trends}
    Institutions: {notes.involved_institutions}
    Policy Context: {notes.policy_implications}
    Hidden Links: {notes.hidden_relationships}
    
    Format the output cleanly in Markdown with bold headers.
    """
    
    response = llm.invoke(prompt)
    return {"final_analysis": _as_text(response.content)}

# Compiling the Graph
workflow = StateGraph(EngineState)

# Add Nodes
workflow.add_node("intelligent_research", research_node)
workflow.add_node("insight_analysis", analysis_node)

# Set Linear Flow (Can easily become cyclic later)
workflow.add_edge(START, "intelligent_research")
workflow.add_edge("intelligent_research", "insight_analysis")
workflow.add_edge("insight_analysis", END)

research_engine = workflow.compile()