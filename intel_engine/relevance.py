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

Scoring is specificity-aware: a term that appears in *every* retrieved candidate
(e.g. the location "india" for an India query) discriminates poorly, so it is
down-weighted; distinctive terms (e.g. "semiconductor") carry the weight. This is
why four India-only headlines no longer all collapse to an identical score.

It runs on the cheap RSS snippet (title + description), so the expensive
full-text fetch and cognition only ever run on the sources that survive.
"""

import os
import re

from schema import ProcessedArticle, SearchPlan

# Minimum score (0-1) an article must reach to be considered on-topic. Tunable
# via .env without a code change.
RELEVANCE_MIN = float(os.getenv("RELEVANCE_MIN", "0.30"))

# Relative top-up band. The absolute threshold alone proved too blunt: because
# scores are specificity-weighted, they are relative to the candidate set, so a
# fixed bar admits a different share of results for every query. In practice a
# request for 3 sources routinely came back with 1 analysed and 4 dropped at
# 0.25-0.29 — articles that were plainly on topic, and whose loss starved the
# cross-source synthesis step of the 2+ sources it needs to run at all.
#
# So: articles clearing RELEVANCE_MIN are admitted as before. If that leaves
# FEWER than the caller asked for, the shortfall is topped up with the next-best
# articles scoring at least RELEVANCE_BAND x the threshold — never below
# RELEVANCE_FLOOR, so an article matching nothing is still dropped. Topped-up
# articles are reported with their own status ("near") so the console never
# presents a relative admission as if it had cleared the absolute bar.
#
# The band is a fraction of the THRESHOLD, not of the best score in the set. Keyed
# to the best score it behaved erratically — one dominant match pushed the bar up
# and the top-up silently never fired — whereas the threshold is precisely the
# line that defines "on topic", so a fixed fraction of it is predictable and
# explainable to a reader looking at the panel.
RELEVANCE_BAND = float(os.getenv("RELEVANCE_BAND", "0.6"))
RELEVANCE_FLOOR = float(os.getenv("RELEVANCE_FLOOR", "0.15"))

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


def _stem(w: str) -> str:
    """Crude singular/plural fold so 'semiconductors' and 'semiconductor' unify.

    Only trims a trailing 's' on longer words; short words (e.g. 'us', 'gas') are
    left alone. Matching against article text stays substring-based, so trimming
    the *signal* term is enough to catch both forms.
    """
    return w[:-1] if len(w) > 4 and w.endswith("s") else w


def _terms(text: str) -> set[str]:
    """Reduce a phrase to its discriminating, stemmed terms (>=3 chars, no filler)."""
    return {_stem(w) for w in _WORD_RE.findall((text or "").lower())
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


def _specificity(articles: list[ProcessedArticle], signal: set[str]) -> dict[str, float]:
    """Weight each signal term by how well it discriminates within this candidate set.

    A term present in almost every candidate (the query's common denominator, e.g.
    the country name) tells us little about which article is most on-topic, so it
    gets a low weight; a term present in only a few candidates is highly
    distinctive and gets ~full weight. Weight lands in [0.3, 1.0] — never zero, so
    a term always counts for something.
    """
    n = len(articles) or 1
    weights: dict[str, float] = {}
    for term in signal:
        df = sum(1 for a in articles
                 if term in (a.title + " " + (a.content or "")).lower())
        weights[term] = 1.0 - 0.7 * (df / n)      # in all -> 0.3, in one of many -> ~1.0
    return weights


def score_article(
    article: ProcessedArticle,
    signal: set[str],
    spec: dict[str, float] | None = None,
) -> tuple[float, list[str]]:
    """Score one article 0-1 on how well it covers the plan's signal terms.

    A term in the TITLE counts full weight (headlines are the strongest relevance
    signal); a term only in the body counts less. Each term's contribution is
    scaled by its specificity weight (`spec`), so matching a distinctive term is
    worth more than matching one every candidate shares. The score is normalised
    by the best possible (every term matched in-title), so it stays in [0, 1].
    Returns the score and the matched terms, for display/observability.
    """
    if not signal:
        return 1.0, []                 # nothing to judge against — treat as relevant
    spec = spec or {t: 1.0 for t in signal}
    title = (article.title or "").lower()
    body = (article.content or "").lower()
    got = 0.0
    matched: list[str] = []
    for term in signal:
        w = spec.get(term, 1.0)
        if term in title:
            got += 1.0 * w
            matched.append(term)
        elif term in body:
            got += 0.6 * w             # a body-only hit is weaker than a headline hit
            matched.append(term)
    best_possible = sum(spec.get(t, 1.0) for t in signal) or 1.0
    return min(got / best_possible, 1.0), matched


def filter_relevant(
    articles: list[ProcessedArticle],
    plan: SearchPlan,
    *,
    keep: int | None = None,
    min_score: float | None = None,
    keep_at_least: int = 1,
) -> tuple[list[ProcessedArticle], dict]:
    """Screen retrieved articles down to the on-topic ones to analyse.

    Each article gets one of five honest states, so the UI never shows two
    identical situations in different colours:
      * ``analysed`` — cleared the bar and within the requested source count.
      * ``near``     — did NOT clear the absolute bar, but scored close enough to
                        the best result to fill a shortfall in the requested count
                        (see RELEVANCE_BAND). Analysed, and labelled as a near match.
      * ``spare``    — cleared the bar but beyond the source count (on-topic,
                        simply not needed for this run).
      * ``fallback`` — kept only because *nothing* cleared the bar; the best of a
                        weak set, flagged as low-confidence.
      * ``dropped``  — below the bar (off-topic).

    Returns (articles_to_analyse, report). ``report`` is a JSON-safe summary the
    UI renders. Both ``analysed`` and ``near`` articles are returned for cognition.
    """
    threshold = RELEVANCE_MIN if min_score is None else min_score
    signal = plan_signal_terms(plan)
    spec = _specificity(articles, signal)

    scored = [(art, *score_article(art, signal, spec)) for art in articles]
    scored.sort(key=lambda t: t[1], reverse=True)          # best score first

    passed = [t for t in scored if t[1] >= threshold]
    fallback = not passed
    near: list = []
    if fallback:
        analysed = scored[:keep_at_least]                  # never zero-out a run
        spare: list = []
    else:
        analysed = passed[:keep] if keep is not None else passed
        spare = passed[len(analysed):]
        # Top-up: the caller asked for more sources than cleared the bar, and
        # there are strong-relative candidates sitting just underneath it.
        if keep is not None and len(analysed) < keep:
            band_bar = max(RELEVANCE_BAND * threshold, RELEVANCE_FLOOR)
            shortfall = keep - len(analysed)
            near = [t for t in scored
                    if t[1] < threshold and t[1] >= band_bar][:shortfall]
            analysed = analysed + near

    analysed_ids = {id(t[0]) for t in analysed}
    spare_ids = {id(t[0]) for t in spare}
    near_ids = {id(t[0]) for t in near}

    def _status(art) -> str:
        if id(art) in near_ids:
            return "near"
        if id(art) in analysed_ids:
            return "fallback" if fallback else "analysed"
        if id(art) in spare_ids:
            return "spare"
        return "dropped"

    report = {
        "threshold": round(threshold, 2),
        "near": len(near),
        "signal_terms": sorted(signal),
        "evaluated": len(articles),
        # `analysed` counts only the ones that cleared the absolute bar; the
        # topped-up ones are counted separately under `near` so the two are never
        # conflated in the report.
        "analysed": len(analysed) - len(near),
        "spare": len(spare),
        "dropped": sum(1 for (a, _s, _m) in scored if _status(a) == "dropped"),
        "fallback": fallback,
        "items": [
            {
                "title": art.title,
                "source": art.source,
                "score": round(score, 2),
                "matched": matched,
                "status": _status(art),
            }
            for (art, score, matched) in scored
        ],
    }
    return [t[0] for t in analysed], report
