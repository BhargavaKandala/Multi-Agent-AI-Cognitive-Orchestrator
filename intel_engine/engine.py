import os
import re

from langgraph.graph import StateGraph, START, END
from schema import EngineState, ResearchNotes, Critique
from dotenv import load_dotenv

import vision

load_dotenv()

# --- Self-critique loop (the "script -> agent" upgrade) ---
# A critic node grades each drafted brief strictly against its source; on a failed
# grade the graph loops back to the analysis node to rewrite it with the critic's
# feedback. This is the first real use of the LangGraph *cycle* the architecture
# was built for. Enabled by default (it is the headline capability); set
# SELF_CRITIQUE=0 for the fastest possible demo. The retry count is capped so a
# stubborn brief can never loop forever, and the critic runs on the cheap
# extractor model so the overhead is one small local call per source.
SELF_CRITIQUE_ENABLED = os.getenv("SELF_CRITIQUE", "1") != "0"
CRITIQUE_MAX_REVISIONS = int(os.getenv("CRITIQUE_MAX_REVISIONS", "1"))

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

# How much of a document a reasoning prompt may carry. THIS is where truncation
# belongs — not at fetch time.
#
# The storage cap used to be 2,000 characters applied when the page was
# fetched, which meant the rest of the article was never saved at all: 11 of 80
# stored documents sit pinned at exactly 2000, unrecoverable without
# re-fetching a page that may have changed. The archive now keeps the whole
# article (`pipeline._FULLTEXT_CHARS`, 200,000) and the limit applies here,
# where it actually buys something.
#
# 6,000 characters against `num_ctx 4096` tokens: roughly 4 characters per
# token gives about 16,000 characters of window, so 6,000 of article leaves
# generous room for the instructions, the visual block and the research notes
# that share the same prompt. Going to the edge of the window is the dangerous
# option — an over-long prompt is SILENTLY truncated by the runtime, dropping
# the tail with no error, which would remove content the answer was told to use.
#
# `intelligence.extract` has always capped its own prompt (EXTRACT_CHARS,
# 4,000); only these reasoning prompts passed `article.content` uncapped, which
# was harmless at a 2,000-character ceiling and would overflow at 200,000.
ANALYSIS_CHARS = int(os.getenv("ANALYSIS_CHARS", "6000"))


def for_prompt(text: str, limit: int = ANALYSIS_CHARS) -> str:
    """Trim document text to what a prompt can carry, and say so when trimmed.

    The marker matters: a model handed a silently-cut article can state a
    conclusion the missing tail contradicts. Telling it the text is incomplete
    is the difference between a partial answer and a confident wrong one.
    """
    body = text or ""
    if len(body) <= limit:
        return body
    return (body[:limit].rstrip()
            + f"\n\n[TRUNCATED: {len(body):,} characters in the stored "
              f"document, first {limit:,} shown. Do not assume the remainder "
              f"agrees with what is above.]")


EXTRACTOR_MAX_TOKENS = int(os.getenv("EXTRACTOR_MAX_TOKENS", "0"))
# The critic emits a short structured verdict, so a cap keeps it snappy without
# risking truncation of a long answer.
CRITIC_MAX_TOKENS = int(os.getenv("CRITIC_MAX_TOKENS", "400"))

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

# The CRITIC is a third role. It fires once per source (plus on each retry), so
# putting it on a small fast model is a big CPU speed lever. It defaults to the
# extractor's model, so pointing the extractor at a 3B model moves the critic too;
# override CRITIC_MODEL alone if you want the critic on a different model.
CRITIC_PROVIDER = os.getenv("CRITIC_PROVIDER", EXTRACTOR_PROVIDER)
CRITIC_MODEL = os.getenv("CRITIC_MODEL", EXTRACTOR_MODEL)

# Hosted fallback for the reasoner — used ONLY if the local reasoner call raises.
REASONER_FALLBACK_PROVIDER = os.getenv("REASONER_FALLBACK_PROVIDER", "sarvam")
REASONER_FALLBACK_MODEL = os.getenv("REASONER_FALLBACK_MODEL",
                                    os.getenv("LLM_MODEL") or "sarvam-30b")

# Sarvam's sovereign inference endpoint (OpenAI wire-compatible).
SARVAM_BASE_URL = os.getenv("SARVAM_BASE_URL", "https://api.sarvam.ai/v1")


# Per-request ceiling on a single model call. Without it, a stalled local
# inference (the known "zombie inference" trap on this machine) hangs the worker
# thread indefinitely and the console spins with no error. One call is a brief, a
# critique or a note extraction — the slowest observed is well under this, so the
# timeout only ever fires on a genuine stall. Retries are disabled: on CPU a retry
# doubles the wait for something that is not going to succeed.
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "240"))


def _build_chat(provider: str, model: str, max_tokens: int = 0):
    """Construct a chat model for one provider. Everything is ChatOpenAI.

    `max_tokens` (>0) caps the response length — for Ollama this becomes
    num_predict, the main CPU speed lever. 0 leaves it uncapped.
    """
    from langchain_openai import ChatOpenAI

    extra = {"max_tokens": max_tokens} if max_tokens and max_tokens > 0 else {}
    # A hung call must surface as an error, not as an indefinite wait.
    extra.update(timeout=LLM_TIMEOUT, max_retries=0)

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
    """Return the chat model configured for a task role ('extractor'/'critic'/'reasoner')."""
    if role == "extractor":
        return _build_chat(EXTRACTOR_PROVIDER, EXTRACTOR_MODEL, EXTRACTOR_MAX_TOKENS)
    if role == "critic":
        return _build_chat(CRITIC_PROVIDER, CRITIC_MODEL, CRITIC_MAX_TOKENS)
    return _build_chat(REASONER_PROVIDER, REASONER_MODEL, REASONER_MAX_TOKENS)


# The model roster, as a first-class concept. The engine deliberately runs a
# MIXED stack rather than one model for everything — each cognitive role gets the
# smallest model that does its job well:
#
#   SLM (small language model, ~3B)  — high-frequency structured extraction. Runs
#       on every source and every query plan, so speed matters more than depth.
#   LLM (~8B)                        — the judgement roles: grading a brief for
#       fabrication, and writing the prose. Depth matters more than speed, and a
#       3B was measured and rejected for the critic (it over-flags valid analysis).
#   VLM (vision-language, ~1.8B)     — reads the article's lead image.
#
# Every one of them is local, CPU-pinned and served by the same Ollama daemon over
# the same OpenAI-compatible wire format. This table is what /api/health publishes
# and what the console renders, so the claim "mixed local model stack" is
# verifiable at a glance rather than asserted in a slide.
# Size threshold, in billions of parameters, below which a model is reported as a
# SLM rather than a LLM.
SLM_MAX_B = float(os.getenv("SLM_MAX_B", "5"))
# Parameter count as models advertise it in their name: "llama3.2-3b-cpu" -> 3.
# Requires the trailing "b", so "llama3-cpu" does NOT match its version number.
_PARAM_RE = re.compile(r"(?:^|[-:._])(\d+(?:\.\d+)?)b(?:$|[-:._])", re.I)


def model_class(model: str, role: str = "") -> tuple[str, str]:
    """Classify a model as SLM / LLM / VLM. Returns (class, size label).

    Derived from the configured model, never hardcoded per role — the roles are
    re-pointed from .env, so a fixed label would start lying the moment someone
    moved the extractor onto a bigger model. When the size cannot be read from the
    name the honest answer is the conservative one: report it as a LLM with an
    unknown size rather than asserting "small".
    """
    if role == "vision":
        return "VLM", ""
    found = _PARAM_RE.search(model or "")
    if not found:
        return "LLM", ""
    billions = float(found.group(1))
    label = f"{found.group(1)}B"
    return ("SLM" if billions < SLM_MAX_B else "LLM"), label


def _row(role: str, key: str, model_id: str, note: str) -> dict:
    cls, size = model_class(model_id.split(":", 1)[-1], key)
    return {"role": role, "key": key, "class": cls, "model": model_id,
            "note": (f"{size} · {note}" if size else note)}


def model_roster() -> list[dict]:
    """The full local model stack, one row per cognitive role."""
    extractor_cls, _ = model_class(EXTRACTOR_MODEL, "extractor")
    return [
        _row("Query planning + research notes", "extractor",
             f"{EXTRACTOR_PROVIDER}:{EXTRACTOR_MODEL}",
             "highest-frequency call — runs on every source"
             if extractor_cls == "LLM" else
             "high frequency — smallest model that holds the schema"),
        _row("Fact-check / self-critique", "critic",
             f"{CRITIC_PROVIDER}:{CRITIC_MODEL}",
             "judgement role — a 3B over-flags valid analysis"),
        _row("Strategic brief + cross-source synthesis", "reasoner",
             f"{REASONER_PROVIDER}:{REASONER_MODEL}",
             f"decode capped at {REASONER_MAX_TOKENS} tokens"),
        _row("Lead-image evidence", "vision",
             f"{vision.VISION_PROVIDER}:{vision.VISION_MODEL}",
             f"up to {vision.VISION_MAX_IMAGES} image(s) per run"
             if vision.VISION_ENABLED else "disabled (VISION_ENABLED=0)"),
    ]


def active_models() -> dict:
    """What /api/health reports — proves which local models are wired in."""
    return {
        "extractor": f"{EXTRACTOR_PROVIDER}:{EXTRACTOR_MODEL}",
        "critic": f"{CRITIC_PROVIDER}:{CRITIC_MODEL}",
        "reasoner": f"{REASONER_PROVIDER}:{REASONER_MODEL}",
        "vision": f"{vision.VISION_PROVIDER}:{vision.VISION_MODEL}",
        "reasoner_fallback": f"{REASONER_FALLBACK_PROVIDER}:{REASONER_FALLBACK_MODEL}",
        # Decode caps in effect (CPU speed lever); 0 = uncapped.
        "reasoner_max_tokens": REASONER_MAX_TOKENS,
        "extractor_max_tokens": EXTRACTOR_MAX_TOKENS,
        # Self-correction: critic-grades-then-revises loop.
        "self_critique": (f"on · up to {CRITIQUE_MAX_REVISIONS} revision"
                          if SELF_CRITIQUE_ENABLED else "off"),
        # Multimodal: does the engine read the article's picture too?
        "vision_enabled": vision.VISION_ENABLED,
        "roster": model_roster(),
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


# Build the role models once at import time.
extractor_llm = get_llm("extractor")
critic_llm = get_llm("critic")
reasoner_llm = get_llm("reasoner")


def _reason_invoke(prompt):
    """Call the reasoner locally; fall back to hosted Sarvam on any failure."""
    try:
        return reasoner_llm.invoke(prompt)
    except Exception:
        fallback = _build_chat(REASONER_FALLBACK_PROVIDER, REASONER_FALLBACK_MODEL,
                               REASONER_MAX_TOKENS)
        return fallback.invoke(prompt)


def reason(prompt: str):
    """Public entry to the reasoning model, for callers outside the graph.

    Sprint 5's RAG path needs the reasoner without entering the per-article
    LangGraph cycle. Exposed rather than letting another module reach into
    `_reason_invoke`, so the local-then-hosted fallback stays in one place.
    """
    return _reason_invoke(prompt)


# Node 0: the vision pass — read the article's lead image before reasoning about
# the article. It runs FIRST so everything downstream (research notes, brief,
# critic) sees the picture as evidence alongside the text. Skipped silently when
# vision is off, when this source is outside the run's image budget, or when the
# publisher advertised no image — in which case the run is exactly as it was in
# v0.9 and nothing is lost.
def vision_node(state: EngineState) -> dict:
    article = state["article"]
    if not state.get("vision_ok", True) or not article.image_url:
        return {"visual": None}
    return {"visual": vision.describe_image(article.image_url)}


def _visual_block(state: EngineState) -> str:
    """Render the VLM's reading of the image for inclusion in a text prompt.

    Returns "" when there is no visual evidence, so prompts stay identical to the
    text-only versions and no model is told about an image that does not exist.
    The provenance is stated explicitly ("described by a vision model") so the
    reasoning layer treats it as an observation, not as the publisher's own words.
    """
    visual = state.get("visual")
    if visual is None:
        return ""
    return (
        f"\n    Visual evidence (the article's lead image, as read by a vision "
        f"model — an observation of the picture, not text from the article):\n"
        f"    {visual.description}\n"
    )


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
    Content: {for_prompt(article.content)}
    {_visual_block(state)}"""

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

    # On a revision pass (the self-critique loop sent this brief back), fold the
    # critic's specific complaints into the prompt so the rewrite fixes them
    # instead of repeating them.
    revision = state.get("revision", 0)
    critique = state.get("critique")
    revise_note = ""
    if revision > 0 and critique is not None and not critique.passed:
        issues = "; ".join(critique.issues) if critique.issues else "unsupported claims were found"
        revise_note = (
            f"\n\n    REVISION {revision}: a fact-checking reviewer REJECTED your previous"
            f" draft.\n    Issues to fix: {issues}\n    Reviewer guidance: "
            f"{critique.guidance or 'Remove or ground every unsupported claim; stay strictly within the source.'}\n"
            f"    Rewrite the brief so none of these problems remain. Do not invent"
            f" anything not in the source."
        )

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
    Content: {for_prompt(article.content)}
    {_visual_block(state)}
    Research Insights:
    {insights}

    Format the output cleanly in Markdown with bold headers. Do NOT fabricate
    dates, recipients, memo letterheads, or any specifics not grounded in the
    provided content — rely only on what the sources actually say.{revise_note}
    """

    # Second call OUT to the LLM: sends the prompt and gets back the finished,
    # human-readable brief (Markdown text). This runs on the LOCAL reasoner
    # (llama3), and only if that fails does it fall back to hosted Sarvam.
    # response.content is the brief text.
    response = _reason_invoke(prompt)
    # Count this analysis pass so the self-critique loop stays bounded.
    return {"final_analysis": response.content, "revision": revision + 1}


# Node 3: the self-critic — grades the drafted brief strictly against its source.
def critic_node(state: EngineState) -> dict:
    article = state["article"]
    notes = state.get("research_notes")
    brief = state.get("final_analysis") or ""
    user_query = state.get("user_query", "")

    notes_txt = notes.model_dump() if notes is not None else "none extracted"

    # The critic runs on its own (small, fast) model — it fires on every source —
    # and uses json_schema so a small local model returns a reliable structured
    # verdict rather than free prose.
    critic = critic_llm.with_structured_output(Critique, method="json_schema")
    prompt = f"""
    You are a rigorous fact-checking editor. Judge the BRIEF below against the
    source content and research notes provided.

    This is a strategic brief, so forward-looking analysis, likely next steps, and
    reasoned implications are EXPECTED and allowed — do not fail those. Fail the
    brief (passed=false) ONLY for:
      1. FABRICATION — a specific name, date, number, quote, organisation, or event
         stated as fact that does not appear in the source/notes; or
      2. OFF-TOPIC — it does not address the user's request.

    Judge predictions and analysis leniently; judge concrete facts strictly.
    ALLOWED (do NOT flag): "chipmakers may evaluate India fabs", "this is likely to
      intensify competition", "the policy could attract investment" — these are
      hedged analysis, not claims of fact.
    FAIL (flag): "On 3 March 2026, Modi and TSMC signed a $40bn deal for 3 fabs" when
      the source never says this — invented date, party, number and event.
    If nothing is fabricated and the request is addressed, PASS it (passed=true).

    User's request: "{user_query}"
    Source title: {article.title}
    Source content: {article.content}
    {_visual_block(state)}
    Research notes: {notes_txt}

    IMPORTANT: the visual evidence above (if present) is part of the source. A
    claim supported by what the image shows is GROUNDED, not fabricated.

    BRIEF under review:
    {brief}

    If passed=false, you MUST name each offending claim in `issues` and give short
    `guidance` for the rewrite. If passed=true, leave issues empty.
    """
    try:
        verdict = critic.invoke(prompt)
    except Exception:
        # Fail-open: the critic is an enhancement, not a gate that should crash a
        # run. If it can't produce a structured verdict, let the brief stand.
        verdict = Critique(passed=True, issues=[], guidance=None)
    return {"critique": verdict}


# Router: after the critic, either finish or loop back to rewrite the brief.
def route_after_critic(state: EngineState) -> str:
    verdict = state.get("critique")
    revision = state.get("revision", 0)
    # Loop back to analysis only if the brief failed AND we have retries left.
    if verdict is not None and not verdict.passed and revision <= CRITIQUE_MAX_REVISIONS:
        return "insight_analysis"
    return END


# Wiring the stages into a graph (this is the "LangGraph brain").
# Linear base:  START -> [vision] -> research -> analysis -> END.
# With self-critique ON, analysis -> critic -> (loop back to analysis | END). That
# loop is the first real use of the cycle LangGraph was chosen for.
# The vision node is added only when the vision layer is enabled, so a text-only
# deployment compiles the exact same graph it always did.
workflow = StateGraph(EngineState)
workflow.add_node("intelligent_research", research_node)
workflow.add_node("insight_analysis", analysis_node)

if vision.VISION_ENABLED:
    workflow.add_node("visual_reading", vision_node)
    workflow.add_edge(START, "visual_reading")
    workflow.add_edge("visual_reading", "intelligent_research")
else:
    workflow.add_edge(START, "intelligent_research")

workflow.add_edge("intelligent_research", "insight_analysis")

if SELF_CRITIQUE_ENABLED:
    workflow.add_node("critique_review", critic_node)
    workflow.add_edge("insight_analysis", "critique_review")
    # Conditional cycle: a rejected brief routes back to analysis for a rewrite;
    # a passing (or retry-exhausted) brief ends the graph.
    workflow.add_conditional_edges(
        "critique_review", route_after_critic,
        {"insight_analysis": "insight_analysis", END: END},
    )
else:
    workflow.add_edge("insight_analysis", END)

# `research_engine` is what api.py calls with .invoke() for each article.
research_engine = workflow.compile()


# ---------------------------------------------------------------------------
# Cross-source synthesis (run-level) — one consolidated, cited brief over ALL
# analysed sources. The per-source graph above handles one article at a time;
# this operates on their combined output to answer the user's request as a whole,
# tagging every claim with the source it came from ([Source N]) so the brief stays
# traceable. Runs once per run, on the reasoner model.
# ---------------------------------------------------------------------------

def synthesize_across_sources(user_query: str, sources: list[dict]) -> str:
    """Consolidate per-source findings into a single cited cross-source brief.

    `sources` is the list of finished per-source records (index, title, source,
    notes dict, analysis text). Returns Markdown with inline [Source N] citations.
    Best-effort: on any model failure it returns "" and the per-source briefs stand.
    """
    if not sources:
        return ""

    blocks = []
    for s in sources:
        n = s.get("notes") or {}
        # Carry the image reading through to the consolidated brief, so a point
        # that was only visible in a photo or chart can still be cited.
        v = s.get("visual") or {}
        visual_line = (f"  Lead image (read by vision model): {v.get('description')}\n"
                       if v.get("description") else "")
        blocks.append(
            f"[Source {s['index']}] {s.get('title', '')} — {s.get('source', '')}\n"
            f"{visual_line}"
            f"  Trends: {n.get('identified_trends')}\n"
            f"  Institutions: {n.get('involved_institutions')}\n"
            f"  Policy: {n.get('policy_implications')}\n"
            f"  Hidden links: {n.get('hidden_relationships')}\n"
            f"  Per-source brief: {(s.get('analysis') or '')[:600]}"
        )
    corpus = "\n\n".join(blocks)

    prompt = f"""
    You are a senior intelligence analyst. Consolidate the per-source findings
    below into ONE cross-source brief that directly answers the user's request.

    CITATION RULE: every factual claim must cite the source it came from using the
    bracket tag shown, e.g. [Source 1]. Where multiple sources support a point,
    cite them all, e.g. [Source 1][Source 3]. Do not state a fact without a citation.
    Do NOT introduce anything not present in the findings below, and do not invent
    source numbers that are not listed.

    User's request: "{user_query}"

    Per-source findings:
    {corpus}

    Write under 250 words, in Markdown with these bold sections:
    **Bottom line** — the single most important takeaway across sources.
    **Key findings** — the corroborated points, each with citations.
    **Tensions or gaps** — where sources disagree, or what is missing/unverified.
    **Outlook** — likely next steps (clearly framed as analysis).
    """
    try:
        return _reason_invoke(prompt).content
    except Exception:
        return ""
