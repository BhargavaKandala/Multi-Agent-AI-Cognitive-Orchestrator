"""Deterministic grading of a research run.

**CALLS NO MODEL.** The whole point: a score produced by asking a model "how
good was that?" is another paragraph of generated text, not a measurement. Two
identical runs must grade identically, or the quality-over-time plot this sprint
exists to produce is measuring noise.

Everything here is arithmetic over things the verifier counted.

WHAT A SCORE IS AND IS NOT

These numbers measure **how well-sourced an answer is**, not whether it is true.
A confidently wrong claim with a real citation scores well here. Truth would
require checking the passages themselves against the world, which is a different
and much harder problem — and pretending otherwise would be the exact
over-claiming this project is built to avoid.

The sub-scores are reported alongside the composite, never only the composite. A
single number hides which part failed, and which part failed is what tells you
where to send the work back to.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# --- the closed vocabulary of what can be wrong ---------------------------
#
# Typed, not a boolean and not free text. Each defect names the agent that can
# actually do something about it, which is what makes automatic revision
# routing possible rather than guesswork.

FABRICATED_CITATION = "fabricated_citation"
UNCITED_ASSERTION = "uncited_assertion"
UNKNOWN_SOURCE_IN_SYNTHESIS = "unknown_source_in_synthesis"
NO_EVIDENCE = "no_evidence"
INSUFFICIENT_EVIDENCE = "insufficient_evidence"
EMPTY_ANSWER = "empty_answer"

DEFECT_TYPES = (
    FABRICATED_CITATION, UNCITED_ASSERTION, UNKNOWN_SOURCE_IN_SYNTHESIS,
    NO_EVIDENCE, INSUFFICIENT_EVIDENCE, EMPTY_ANSWER,
)

# Which agent can fix each kind of defect.
#
# The routing reasoning:
#   * a fabricated or uncited claim is the ANALYST writing beyond its evidence
#   * a citation the synthesis invented is the SYNTHESISER's own error
#   * no evidence, or evidence too thin to answer from, is a RETRIEVAL problem —
#     send it back to the researcher to look wider, not to the analyst to try
#     harder with the same passages
DEFECT_ROUTE = {
    FABRICATED_CITATION: "analyst",
    UNCITED_ASSERTION: "analyst",
    UNKNOWN_SOURCE_IN_SYNTHESIS: "synthesiser",
    NO_EVIDENCE: "researcher",
    INSUFFICIENT_EVIDENCE: "researcher",
    EMPTY_ANSWER: "synthesiser",
}

# Defects serious enough to justify spending another model call on a revision.
# A thin-evidence run is worth retrying with wider retrieval; an uncited
# sentence is worth asking the analyst to fix. A run with no evidence at all in
# the corpus is NOT retryable — looking again cannot conjure documents that do
# not exist, and retrying it would burn time to reach the same answer.
RETRYABLE = (FABRICATED_CITATION, UNCITED_ASSERTION,
             UNKNOWN_SOURCE_IN_SYNTHESIS, INSUFFICIENT_EVIDENCE)


@dataclass(frozen=True)
class Defect:
    """One specific, named thing wrong with a run."""
    kind: str
    detail: str
    where: str = ""                 # which sub-question, when applicable

    @property
    def route(self) -> str:
        """The agent that can fix this. Empty string when nothing can."""
        return DEFECT_ROUTE.get(self.kind, "")

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE

    def as_dict(self) -> dict:
        return {"kind": self.kind, "detail": self.detail, "where": self.where,
                "route": self.route, "retryable": self.retryable}


# --- the score ------------------------------------------------------------
#
# Weights are a judgement, and they are stated here rather than buried so that
# anyone can disagree with them explicitly. They are NOT fitted to data, because
# there is no labelled data yet to fit them to — see docs/STATE.md.
WEIGHTS = {
    "citation_validity": 0.40,   # does every citation resolve? the hard floor
    "sourcing": 0.30,            # is every assertion cited at all?
    "coverage": 0.20,            # how much of the question got answered
    "evidence_depth": 0.10,      # how much evidence stood behind it
}


@dataclass
class Evaluation:
    citation_validity: float = 0.0
    sourcing: float = 0.0
    coverage: float = 0.0
    evidence_depth: float = 0.0
    composite: float = 0.0
    defects: list[Defect] = field(default_factory=list)
    revisions: int = 0
    scored_s: float = 0.0

    @property
    def passed(self) -> bool:
        """No defect that something could have been done about.

        Deliberately NOT a score threshold. A run can score low simply because
        the corpus is thin, which is not a failure of the run — and failing it
        for that would blame the pipeline for a data gap.
        """
        return not any(d.retryable for d in self.defects)

    def by_route(self) -> dict[str, list[Defect]]:
        out: dict[str, list[Defect]] = {}
        for d in self.defects:
            if d.route:
                out.setdefault(d.route, []).append(d)
        return out

    def as_dict(self) -> dict:
        return {
            "composite": round(self.composite, 3),
            "sub_scores": {
                "citation_validity": round(self.citation_validity, 3),
                "sourcing": round(self.sourcing, 3),
                "coverage": round(self.coverage, 3),
                "evidence_depth": round(self.evidence_depth, 3),
            },
            "weights": WEIGHTS,
            "passed": self.passed,
            "revisions": self.revisions,
            "defects": [d.as_dict() for d in self.defects],
            "defects_by_route": {k: len(v) for k, v in self.by_route().items()},
            "scored_s": round(self.scored_s, 4),
            "claim": ("Measures how well-sourced the answer is, NOT whether it "
                      "is true. A wrong claim with a real citation scores well."),
        }


def _ratio(good: int, total: int) -> float:
    """Guarded division. No evidence scores 0, never a crash and never 1.0."""
    return 0.0 if total <= 0 else max(0.0, min(1.0, good / total))


def defects_from(verdict, sub_results) -> list[Defect]:
    """Turn the verifier's counts into typed, routable defects.

    Deterministic: same verdict in, same defects out, in the same order.
    """
    out: list[Defect] = []

    for n in verdict.invalid_citations:
        out.append(Defect(
            FABRICATED_CITATION,
            f"citation [{n}] was never supplied as a passage"))

    for s in verdict.uncited_sentences:
        out.append(Defect(
            UNCITED_ASSERTION,
            f"asserts without citing: {s[:110]}"))

    for n in verdict.unknown_sources_in_synthesis:
        out.append(Defect(
            UNKNOWN_SOURCE_IN_SYNTHESIS,
            f"the combined answer cited [{n}], which no sub-answer provided"))

    for q, ans in sub_results:
        if ans is None:
            out.append(Defect(
                NO_EVIDENCE,
                "nothing in the corpus matched this sub-question", where=q))
        elif ans.refused:
            out.append(Defect(
                INSUFFICIENT_EVIDENCE,
                "evidence was found but judged too thin to answer from",
                where=q))

    if not verdict.has_answer and verdict.sub_answers > verdict.refused:
        # Sub-answers existed but nothing came out the far end — that is the
        # synthesiser's failure, not a data gap.
        out.append(Defect(EMPTY_ANSWER,
                          "sub-answers existed but no combined answer was produced"))
    return out


def score(verdict, sub_results, *, revisions: int = 0) -> Evaluation:
    """Grade one research run. Pure function, no model, no clock dependence."""
    import time
    t0 = time.perf_counter()

    total_citations = verdict.total_citations
    invalid = len(verdict.invalid_citations) + len(
        verdict.unknown_sources_in_synthesis)
    # Every citation that resolves, over every citation attempted.
    attempted = total_citations + invalid
    citation_validity = _ratio(total_citations, attempted) if attempted else 0.0

    # Sourcing: of the assertions in the final answer, how many carry a citation.
    # `uncited_sentences` is the numerator of the failures; we need a denominator,
    # so an answer with no uncited sentences AND at least one citation is 1.0,
    # and an answer that does not exist is 0.0.
    uncited = len(verdict.uncited_sentences)
    if not verdict.has_answer:
        sourcing = 0.0
    elif uncited == 0:
        sourcing = 1.0
    else:
        # Approximate the assertion count as cited + uncited. Stated as an
        # approximation rather than presented as exact.
        sourcing = _ratio(max(0, total_citations), total_citations + uncited)

    asked = len(sub_results)
    answered = sum(1 for _q, a in sub_results if a is not None and not a.refused)
    coverage = _ratio(answered, asked)

    # Evidence depth: citations per answered sub-question, normalised against a
    # target of 2. Two independent passages behind an answer is the point at
    # which corroboration becomes possible at all.
    depth_target = 2.0
    per_answer = (total_citations / answered) if answered else 0.0
    evidence_depth = max(0.0, min(1.0, per_answer / depth_target))

    composite = (WEIGHTS["citation_validity"] * citation_validity
                 + WEIGHTS["sourcing"] * sourcing
                 + WEIGHTS["coverage"] * coverage
                 + WEIGHTS["evidence_depth"] * evidence_depth)

    ev = Evaluation(
        citation_validity=citation_validity, sourcing=sourcing,
        coverage=coverage, evidence_depth=evidence_depth, composite=composite,
        defects=defects_from(verdict, sub_results), revisions=revisions)
    ev.scored_s = time.perf_counter() - t0
    return ev
