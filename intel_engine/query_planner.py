"""Cognitive query understanding — Step 0 of the pipeline.

This is the fix for the failure mode where a natural-language request like
"CJP protest in India and next steps of protestors and government" was shoved
verbatim into a keyword search and matched almost nothing.

Instead, an LLM reads the request and produces a concrete `SearchPlan`:
optimised search terms plus the user's underlying intent. Retrieval downstream
stays deterministic — it only ever sees concrete search strings, never the
raw prose. That preserves the strict deterministic/cognitive boundary while
making the extractor genuinely understand what is being asked.
"""

from engine import extractor_llm  # the small LOCAL model for cheap extraction
from schema import SearchPlan

_PLANNER_PROMPT = """You are the query planner for an autonomous news-intelligence engine.
Read the user's request and produce a concrete plan for searching live news.

User request:
\"\"\"{prompt}\"\"\"

Rules:
- search_queries: 1 to 3 short keyword queries that a news search engine will
  actually match. Strip filler words (and, next, steps, of). Keep key entities,
  expand acronyms if it helps recall, and include the location when relevant.
- intent: one sentence restating what the user really wants to learn.
- is_forecast: true if they are asking about likely next steps or future
  implications, not only what already happened.
- topic: a 2 to 4 word label.
"""


def plan_search(prompt: str) -> SearchPlan:
    """Turn a natural-language request into a concrete, source-agnostic plan.

    Degrades gracefully: if the model call fails for any reason, the raw prompt
    is used as a single query so retrieval still runs.
    """
    planner = extractor_llm.with_structured_output(SearchPlan, method="json_schema")
    try:
        # Ask the LLM to read the question and return a clean plan (search terms,
        # intent, is-it-a-forecast). This is the "understand" step, before any
        # news is fetched.
        plan = planner.invoke(_PLANNER_PROMPT.format(prompt=prompt))
        # Guard against an empty query list from an over-eager model.
        if not plan.search_queries:
            plan.search_queries = [prompt]
        return plan
    except Exception:
        return SearchPlan(
            search_queries=[prompt],
            intent=prompt,
            is_forecast=False,
            topic=prompt[:40],
        )
