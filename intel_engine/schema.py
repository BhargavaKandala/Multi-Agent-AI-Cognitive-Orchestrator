from pydantic import BaseModel, Field
from typing import List, Optional, TypedDict

# ---------------------------------------------------------------------------
# Shared data contracts. Every layer speaks in these types, so the boundary
# between the deterministic pipeline and the cognitive engine stays explicit.
#
# In plain words: these are the "shapes" of the data as it is handed from one
# file to the next. Each class below is one baton in the relay:
#   SearchPlan       -> what query_planner.py hands to pipeline.py
#   ProcessedArticle -> what pipeline.py hands to engine.py
#   ResearchNotes    -> what engine.py's research stage hands to its analysis stage
#   EngineState      -> the shared clipboard the LLM graph carries through
# ---------------------------------------------------------------------------


# 0. Search Plan — output of the cognitive query-understanding step.
# The engine reads a natural-language request (e.g. "CJP protest in India and
# next steps of protestors and government") and turns it into a concrete,
# source-agnostic plan. This is what makes retrieval query-driven instead of
# keyword-hardcoded.
class SearchPlan(BaseModel):
    search_queries: List[str] = Field(
        description=(
            "1-3 short, high-signal keyword queries a news search would "
            "actually match — key entities and locations, no filler words "
            "like 'and', 'next', 'steps'."
        )
    )
    intent: str = Field(
        description="One sentence restating what the user actually wants to learn."
    )
    is_forecast: bool = Field(
        description=(
            "True when the user wants likely next steps / future implications, "
            "not only what has already happened."
        )
    )
    topic: str = Field(description="A short 2-4 word label for display.")


# 1. Processed Article — a cleaned, deduplicated source item.
# `doc_id` is filled once the article is saved to the local store (store.py); it
# is the provenance key that ties a finding/brief back to its exact source.
class ProcessedArticle(BaseModel):
    title: str
    source: str
    url: str
    published_at: str
    content: str
    doc_id: Optional[str] = None
    # Lead image (og:image / NewsAPI urlToImage). Text-only retrieval throws this
    # away; the vision layer (v0.10) reads it, so the pipeline now carries it.
    image_url: Optional[str] = None


# 2. Research Output Schema — the structured notes the research node must emit.
# Field names are domain-agnostic on purpose: the engine is not tied to any one
# subject (education, defence, policy…); it adapts to whatever was asked.
class ResearchNotes(BaseModel):
    identified_trends: List[str] = Field(description="Key trends mentioned or implied by the source.")
    involved_institutions: List[str] = Field(description="Recurring or key institutions, organisations or actors.")
    policy_implications: Optional[str] = Field(description="Any direct or underlying policy changes or impacts.")
    hidden_relationships: List[str] = Field(description="Connections to broader events or recurring themes not stated outright.")
    # Honest self-assessment from the step that reads the source directly: what is
    # thin, unverified, or missing. Surfaced in the UI so the reader can tell how
    # much weight the grounded facts can bear. Optional — the model may omit it.
    uncertainty: Optional[str] = Field(
        default=None,
        description=(
            "One short, honest sentence on what is unclear, thin, or unverified "
            "in this source — gaps a careful analyst would flag. Empty if the "
            "source is solid and complete."
        ),
    )


# 3. Critique — the self-critic's structured verdict on a drafted brief.
# This is what turns the pipeline into a self-correcting agent: a critic node
# grades the brief strictly against the source, and on a failure the graph loops
# back to rewrite it. Field names are plain so a small local model fills them
# reliably under json_schema.
class Critique(BaseModel):
    passed: bool = Field(
        description=(
            "True ONLY if every claim in the brief is supported by the source and "
            "research notes (no fabricated names, dates, numbers or events) AND the "
            "brief addresses the user's request. Otherwise false."
        )
    )
    issues: List[str] = Field(
        default_factory=list,
        description=(
            "Specific problems found: each unsupported/fabricated claim, or a way "
            "the brief fails to answer the request. Empty if it passed."
        ),
    )
    guidance: Optional[str] = Field(
        default=None,
        description=(
            "One or two concrete instructions for rewriting the brief to fix the "
            "issues. Empty if it passed."
        ),
    )


# 3b. Visual Evidence — what the vision model (VLM) saw in the article's lead
# image. A news photo, chart or map often carries information the body text never
# states ("how large was the crowd", "what does the trend line do"), so reading it
# is a genuine second evidence channel rather than decoration. Kept as plain text
# because small local VLMs follow prose instructions far more reliably than they
# follow json_schema.
class VisualEvidence(BaseModel):
    image_url: str
    description: str = Field(
        description="What the vision model observed in the image, in plain prose."
    )
    model: str = Field(description="The VLM that produced the description.")
    seconds: Optional[float] = Field(
        default=None, description="Wall-clock time the description took."
    )


# 4. LangGraph Shared State — carried through the cognitive graph.
# `user_query` keeps the original request in scope so every node stays on the
# actual topic and can honour a forecast request, rather than analysing in a
# vacuum. `critique` and `revision` support the self-correction cycle: the critic
# writes its verdict into `critique`, and `revision` counts analysis passes so the
# loop is bounded.
# `visual` holds what the VLM read off the article's lead image, and `vision_ok`
# is the caller's per-run budget switch — vision is the most expensive step on
# CPU, so the API grants it to only the first few sources.
class EngineState(TypedDict):
    user_query: str
    article: ProcessedArticle
    research_notes: Optional[ResearchNotes]
    final_analysis: Optional[str]
    critique: Optional[Critique]
    revision: int
    visual: Optional[VisualEvidence]
    vision_ok: bool
