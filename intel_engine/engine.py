import os

from langgraph.graph import StateGraph, START, END
from schema import EngineState, ResearchNotes
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Provider factory — the single seam where each cognitive task's model is
# chosen. There are now two ROLES, so the cheap work runs on a small LOCAL
# model and only the heavy reasoning reaches for a bigger one:
#
#   "extractor"  — query planning + research-note extraction. Small, fast, runs
#                  LOCALLY through Ollama (e.g. qwen3:4b). Spends zero API tokens.
#   "reasoner"   — the final strategic brief. Local by default (llama3), with an
#                  automatic fall back to hosted Sarvam if the local call fails.
#
# Every model here is reached over an OpenAI-compatible endpoint via LangChain's
# ChatOpenAI, so Ollama (local), Sarvam (hosted), a fine-tuned checkpoint, or an
# on-prem server are all the SAME code path — only the base_url + model change.
# No Ollama SDK and no new compiled dependency (SAC-safe): Ollama is a separate
# local process we just talk HTTP to.
# ---------------------------------------------------------------------------

LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))

# Decode cap (maps to Ollama's num_predict via the OpenAI `max_tokens` field).
# This is the single biggest CPU speed lever: on a local model, generation time is
# roughly linear in the number of output tokens, so bounding the brief bounds the
# worst-case run time. The reasoner (free-form prose that can ramble) is capped;
# the extractor is left uncapped by default (0) so its structured JSON is never
# truncated mid-object. Both are tunable in .env — no code change.
REASONER_MAX_TOKENS = int(os.getenv("REASONER_MAX_TOKENS", "512"))
EXTRACTOR_MAX_TOKENS = int(os.getenv("EXTRACTOR_MAX_TOKENS", "0"))

# Local Ollama server (OpenAI wire-compatible). One daemon, many models.
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")

# Per-role provider + model. Defaults are fully local; override in .env.
# llama3 (8B, non-thinking) is used for BOTH roles: it follows json_schema
# reliably and, unlike qwen3's thinking mode, does not spend minutes "reasoning"
# out loud before answering. On a machine whose GPU runner is healthy you can
# point the extractor at a smaller/faster model here.
EXTRACTOR_PROVIDER = os.getenv("EXTRACTOR_PROVIDER", "ollama")
EXTRACTOR_MODEL = os.getenv("EXTRACTOR_MODEL", "llama3")
REASONER_PROVIDER = os.getenv("REASONER_PROVIDER", "ollama")
REASONER_MODEL = os.getenv("REASONER_MODEL", "llama3")

# Hosted fallback for the reasoner — used ONLY if the local reasoner call raises.
REASONER_FALLBACK_PROVIDER = os.getenv("REASONER_FALLBACK_PROVIDER", "sarvam")
REASONER_FALLBACK_MODEL = os.getenv("REASONER_FALLBACK_MODEL",
                                    os.getenv("LLM_MODEL") or "sarvam-30b")

# Sarvam's sovereign inference endpoint (OpenAI wire-compatible).
SARVAM_BASE_URL = os.getenv("SARVAM_BASE_URL", "https://api.sarvam.ai/v1")


def _build_chat(provider: str, model: str, max_tokens: int = 0):
    """Construct a chat model for one provider. Everything is ChatOpenAI.

    `max_tokens` (>0) caps the response length — for Ollama this becomes
    num_predict, the main CPU speed lever. 0 leaves it uncapped.
    """
    from langchain_openai import ChatOpenAI

    extra = {"max_tokens": max_tokens} if max_tokens and max_tokens > 0 else {}

    if provider == "ollama":
        # Local server. api_key is required by the client but never checked.
        return ChatOpenAI(model=model, temperature=LLM_TEMPERATURE,
                          api_key="ollama", base_url=OLLAMA_BASE_URL, **extra)
    if provider == "sarvam":
        api_key = os.getenv("SARVAM_API_KEY")
        if not api_key:
            raise ValueError(
                "SARVAM_API_KEY is not set. Add it to the project .env "
                "(get one at https://dashboard.sarvam.ai)."
            )
        return ChatOpenAI(model=model, temperature=LLM_TEMPERATURE,
                          api_key=api_key, base_url=SARVAM_BASE_URL, **extra)
    raise ValueError(f"Unsupported provider {provider!r}. Use 'ollama' or 'sarvam'.")


def get_llm(role: str = "reasoner"):
    """Return the chat model configured for a task role ('extractor'/'reasoner')."""
    if role == "extractor":
        return _build_chat(EXTRACTOR_PROVIDER, EXTRACTOR_MODEL, EXTRACTOR_MAX_TOKENS)
    return _build_chat(REASONER_PROVIDER, REASONER_MODEL, REASONER_MAX_TOKENS)


def active_models() -> dict:
    """What /api/health reports — proves which local models are wired in."""
    return {
        "extractor": f"{EXTRACTOR_PROVIDER}:{EXTRACTOR_MODEL}",
        "reasoner": f"{REASONER_PROVIDER}:{REASONER_MODEL}",
        "reasoner_fallback": f"{REASONER_FALLBACK_PROVIDER}:{REASONER_FALLBACK_MODEL}",
        # Decode caps in effect (CPU speed lever); 0 = uncapped.
        "reasoner_max_tokens": REASONER_MAX_TOKENS,
        "extractor_max_tokens": EXTRACTOR_MAX_TOKENS,
    }


def warm_up() -> bool:
    """Load the local model into RAM ahead of the first real query.

    A cold Ollama model load adds several seconds to the first request. Calling
    this at server start (in the background) hides that latency so a live demo's
    first run is not the slowest. Best-effort: any failure (e.g. Ollama not up
    yet) is swallowed — the model simply loads lazily on the first real call.
    """
    try:
        extractor_llm.invoke("ready")
        return True
    except Exception:
        return False


# Build the two role models once at import time.
extractor_llm = get_llm("extractor")
reasoner_llm = get_llm("reasoner")


def _reason_invoke(prompt):
    """Call the reasoner locally; fall back to hosted Sarvam on any failure."""
    try:
        return reasoner_llm.invoke(prompt)
    except Exception:
        fallback = _build_chat(REASONER_FALLBACK_PROVIDER, REASONER_FALLBACK_MODEL,
                               REASONER_MAX_TOKENS)
        return fallback.invoke(prompt)


# Node 1: Step 3 — Intelligent Research
def research_node(state: EngineState) -> dict:
    article = state["article"]
    user_query = state.get("user_query", "")

    # Force the LLM to output according to the strict ResearchNotes structure.
    # method="json_schema" constrains generation to the schema via a grammar.
    # Local models (Ollama) follow this far more reliably than tool-calling, and
    # hosted Sarvam supports it too — so the same line works for both. (Tool
    # calling was the old path; small local models emit invalid/empty tool calls.)
    structured_llm = extractor_llm.with_structured_output(ResearchNotes, method="json_schema")

    # Domain-agnostic prompt. The engine adapts to whatever the user asked —
    # nothing here is hardcoded to any subject. The user's request is passed in
    # so the research stays anchored to what they actually want to learn.
    prompt = f"""
    You are an elite intelligence researcher. Do not summarize the article.
    Read between the lines to uncover context, implicit impacts, and underlying
    trends that bear on the user's request.

    Be honest about the limits of THIS source: in the `uncertainty` field, note in
    one short sentence what is thin, unverified, or missing — or leave it empty if
    the source is solid. This is the reader's guide to how much the facts can bear.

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
            f"    Hidden Links: {notes.hidden_relationships}\n"
            f"    Known uncertainty: {notes.uncertainty or 'none flagged'}"
        )
    else:
        insights = "(No structured notes were extracted for this source — reason from the raw data below.)"

    # The brief must answer the user's actual question — including forward-looking
    # "what happens next" requests — rather than a fixed template topic.
    prompt = f"""
    You are a senior strategic analyst. Synthesize the raw news and the research
    notes into a focused intelligence brief that directly addresses the request.

    User's request: "{user_query}"

    Be concise — one or two sentences per point, well under 180 words total. On a
    local CPU model, a shorter brief is also a faster one. Cover explicitly:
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
    # human-readable brief (Markdown text). This runs on the LOCAL reasoner
    # (llama3), and only if that fails does it fall back to hosted Sarvam.
    # response.content is the brief text.
    response = _reason_invoke(prompt)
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