"""Deterministic relevance gate — Step 2.5 (between retrieval and cognition).

Retrieval is keyword-level, so it can surface a loosely-related article — e.g. a
"Nepal floods" story for a "semiconductor policy" query. Handing that off-topic
source to the engine wastes a full ~1-3 min CPU cognition cycle and pollutes the
final brief. This gate scores every retrieved article against the search plan and
drops the clearly-irrelevant ones BEFORE they reach the engine.

Two deliberate design choices:
  * It is DETERMINISTIC — plain lexical scoring, no LLM call, so it adds no new
    failure surface and costs effectively nothing on CPU.
  * It is BEST-EFFORT and never zero-outs a run: if no article clears the bar it
    keeps the best-scoring one(s), so there is always something to analyse.

It runs on the cheap RSS snippet (title + description), so the expensive
full-text fetch and cognition only ever run on the sources that survive.
"""

import os
import re

from schema import ProcessedArticle, SearchPlan

# Minimum score (0-1) an article must reach to be considered on-topic. Tunable
# via .env without a code change. 0.30 keeps anything with a solid headline or
# strong body match and drops sources that share no signal terms at all.
RELEVANCE_MIN = float(os.getenv("RELEVANCE_MIN", "0.30"))

# Generic filler that carries no topic signal. Stripped from the search plan so a
# query like "latest India semiconductor policy developments" reduces to the
# terms that actually discriminate: {india, semiconductor, policy}.
_FILLER = {
    "the", "a", "an", "of", "and", "or", "to", "in", "on", "for", "with", "by",
    "at", "from", "as", "is", "are", "be", "this", "that", "these", "those",
    "next", "step", "steps", "latest", "recent", "update", "updates", "new",
    "development", "developments", "news", "report", "reports", "about", "into",
    "over", "after", "amid", "vs", "what", "how", "why", "when", "who", "will",
    "likely", "future", "current", "plan", "plans",
}

_WORD_RE = re.compile(r"[a-z0-9]+")


def _terms(text: str) -> set[str]:
    """Reduce a phrase to its discriminating lowercase terms (>=3 chars, no filler)."""
    return {w for w in _WORD_RE.findall((text or "").lower())
            if len(w) >= 3 and w not in _FILLER}


def plan_signal_terms(plan: SearchPlan) -> set[str]:
    """The set of terms an on-topic article should touch.

    Built only from the deliberately-distilled parts of the plan — the concrete
    search queries and the short topic label — not the free-text intent, which
    is a full sentence and would dilute the signal with generic words.
    """
    signal: set[str] = set()
    for q in plan.search_queries:
        signal |= _terms(q)
    signal |= _terms(plan.topic)
    return signal


def score_article(article: ProcessedArticle, signal: set[str]) -> tuple[float, list[str]]:
    """Score one article 0-1 on how well it covers the plan's signal terms.

    A term found in the TITLE counts full weight (headlines are the strongest
    relevance signal); a term found only in the body counts less. The score is
    the summed weight over the number of signal terms, capped at 1.0. Returns the
    score and the list of terms that matched, for display/observability.
    """
    if not signal:
        return 1.0, []          # nothing to judge against — treat as relevant
    title = (article.title or "").lower()
    body = (article.content or "").lower()
    weight = 0.0
    matched: list[str] = []
    for term in signal:
        if term in title:
            weight += 1.0
            matched.append(term)
        elif term in body:
            weight += 0.6       # a body-only hit is weaker than a headline hit
            matched.append(term)
    return min(weight / len(signal), 1.0), matched


def filter_relevant(
    articles: list[ProcessedArticle],
    plan: SearchPlan,
    *,
    keep: int | None = None,
    min_score: float | None = None,
    keep_at_least: int = 1,
) -> tuple[list[ProcessedArticle], dict]:
    """Screen retrieved articles down to the on-topic ones.

    Scores every article, keeps those at/above `min_score` (highest first), and
    caps the survivors at `keep`. If nothing clears the bar, keeps the top
    `keep_at_least` so a run is never left with zero sources.

    Returns (kept_articles, report). `report` is a small JSON-safe summary the UI
    can render to make the screening step visible ("screened N → kept K").
    """
    threshold = RELEVANCE_MIN if min_score is None else min_score
    signal = plan_signal_terms(plan)

    scored = [(art, *score_article(art, signal)) for art in articles]
    scored.sort(key=lambda t: t[1], reverse=True)          # best score first

    passed = [t for t in scored if t[1] >= threshold]
    if not passed:                                         # never zero-out a run
        passed = scored[:keep_at_least]
    if keep is not None:
        passed = passed[:keep]

    kept_ids = {id(t[0]) for t in passed}
    report = {
        "threshold": round(threshold, 2),
        "signal_terms": sorted(signal),
        "evaluated": len(articles),
        "kept": len(passed),
        "dropped": len(articles) - len(passed),
        "items": [
            {
                "title": art.title,
                "source": art.source,
                "score": round(score, 2),
                "matched": matched,
                "kept": id(art) in kept_ids,
            }
            for (art, score, matched) in scored
        ],
    }
    return [t[0] for t in passed], report
