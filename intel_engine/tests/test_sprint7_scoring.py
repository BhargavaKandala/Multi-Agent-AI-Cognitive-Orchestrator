"""Sprint 7 — deterministic grading, typed defects, bounded revision.

NO TEST CALLS A MODEL. The scorer and the defect vocabulary are pure arithmetic
over counts, which is exactly why they can be tested properly: the same input
must always produce the same score, and that claim is only meaningful if a test
can check it without a model in the way.

The two tests the sprint brief insists on are sections 4 and 5: a deliberately
fabricated answer must be caught, and a deliberately well-grounded one must pass
without being over-flagged. v1 measured both failure directions, so both are
checked here.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import retrieval  # noqa: E402
from agents import scoring, verifier  # noqa: E402
from agents.revision import MAX_REVISIONS, needs_revision, plan_revision  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


def _hit(uid, doc, text, src="UGC", tier=1):
    return retrieval.Hit(chunk_uid=uid, document_id=doc, ordinal=0, text=text,
                         score=0.9, title="T", url=f"http://x/{doc}",
                         source_name=src, authority_tier=tier)


def _graded(answer_text, hits, sub_answer_text=None, sources=None):
    """Build a (verdict, sub_results) pair the way the graph does."""
    ctx = retrieval.build_context(hits)
    ans = retrieval.validate(sub_answer_text or answer_text, ctx)
    sub = [("q", ans)]
    v = verifier.verify(sub, answer_text,
                        synthesis_sources=sources if sources is not None
                        else {c.n for c in ctx.citations})
    return v, sub


def main() -> int:
    good_hits = [_hit("u1", 11, "Funding rose to five percent of GDP."),
                 _hit("u2", 22, "Enrolment grew by two percent.")]

    print("=== 1. The score is deterministic ===")
    v, sub = _graded("Funding rose [1] and enrolment grew [2].", good_hits)
    a = scoring.score(v, sub)
    b = scoring.score(v, sub)
    check("same input gives the same composite", a.composite == b.composite,
          f"{a.composite:.4f}")
    check("same input gives the same sub-scores",
          a.as_dict()["sub_scores"] == b.as_dict()["sub_scores"])
    check("same input gives identical defects, in the same order",
          [d.as_dict() for d in a.defects] == [d.as_dict() for d in b.defects],
          "a chart built on an unstable score plots noise")

    print("\n=== 2. Weights ===")
    check("the weights sum to exactly 1.0",
          abs(sum(scoring.WEIGHTS.values()) - 1.0) < 1e-9,
          "otherwise every composite is silently rescaled")
    check("citation validity carries the most weight",
          max(scoring.WEIGHTS, key=scoring.WEIGHTS.get) == "citation_validity")
    check("the weights travel with the score",
          a.as_dict()["weights"] == scoring.WEIGHTS,
          "a weight change must not silently break comparability")
    check("sub-scores are reported, not just the composite",
          len(a.as_dict()["sub_scores"]) == 4,
          "one number hides which part failed")
    check("the score states it is about sourcing, not truth",
          "NOT whether it is true" in a.as_dict()["claim"])

    print("\n=== 3. Score bounds ===")
    for name, val in a.as_dict()["sub_scores"].items():
        check(f"{name} is within 0..1", 0.0 <= val <= 1.0, f"{val}")
    check("composite is within 0..1", 0.0 <= a.composite <= 1.0)

    print("\n=== 4. A FABRICATED answer is caught ===")
    # The model cited [7] when only two passages existed.
    fv, fsub = _graded("Funding collapsed entirely [7].", good_hits,
                       sub_answer_text="Funding collapsed entirely [7].",
                       sources={1, 2})
    fab = scoring.score(fv, fsub)
    kinds = {d.kind for d in fab.defects}
    check("a fabricated citation produces a defect",
          scoring.FABRICATED_CITATION in kinds, str(sorted(kinds)))
    check("citation validity collapses", fab.citation_validity < 0.5,
          f"{fab.citation_validity:.3f}")
    check("the run does not pass", fab.passed is False)
    check("the defect routes to the analyst",
          all(d.route == "analyst" for d in fab.defects
              if d.kind == scoring.FABRICATED_CITATION),
          "the analyst wrote beyond its evidence")

    uv, usub = _graded(
        "Funding rose [1]. Enrolment collapsed across every single state.",
        good_hits, sub_answer_text="Funding rose [1].")
    unc = scoring.score(uv, usub)
    check("an uncited assertion produces a defect",
          scoring.UNCITED_ASSERTION in {d.kind for d in unc.defects})
    check("it lowers the sourcing score", unc.sourcing < 1.0,
          f"{unc.sourcing:.3f}")

    iv, isub = _graded("Claim [9].", good_hits,
                       sub_answer_text="Claim [1].", sources={1})
    inv = scoring.score(iv, isub)
    check("a synthesis citing a source no sub-answer gave is caught",
          scoring.UNKNOWN_SOURCE_IN_SYNTHESIS in {d.kind for d in inv.defects})

    print("\n=== 5. A GROUNDED answer passes (no over-flagging) ===")
    # v1 measured the opposite failure too: a small model over-flagging valid
    # analysis. A clean answer must not be penalised.
    check("a fully-cited answer has no retryable defect", a.passed is True,
          f"defects: {[d.kind for d in a.defects]}")
    check("its citation validity is perfect", a.citation_validity == 1.0)
    check("its sourcing is perfect", a.sourcing == 1.0)
    check("it scores well overall", a.composite >= 0.9, f"{a.composite:.3f}")
    check("a grounded answer beats a fabricated one",
          a.composite > fab.composite,
          f"{a.composite:.3f} vs {fab.composite:.3f}")

    print("\n=== 6. A thin corpus is not blamed on the run ===")
    nv = verifier.verify([("q", None)], "", synthesis_sources=set())
    none = scoring.score(nv, [("q", None)])
    check("no evidence produces a defect", scoring.NO_EVIDENCE in
          {d.kind for d in none.defects})
    check("but that defect is NOT retryable",
          not any(d.retryable for d in none.defects
                  if d.kind == scoring.NO_EVIDENCE),
          "looking again cannot conjure documents that do not exist")
    check("so the run still 'passes'", none.passed is True,
          "a data gap is not a failure of the pipeline")
    check("coverage reflects that nothing was answered", none.coverage == 0.0)
    check("the defect routes to the researcher",
          scoring.DEFECT_ROUTE[scoring.NO_EVIDENCE] == "researcher")

    rv = verifier.verify(
        [("q", retrieval.validate(f"{retrieval.REFUSAL_MARKER} no",
                                  retrieval.build_context(good_hits)))],
        "", synthesis_sources=set())
    ref = scoring.score(rv, [("q", retrieval.validate(
        f"{retrieval.REFUSAL_MARKER} no", retrieval.build_context(good_hits)))])
    check("thin-but-present evidence IS retryable",
          any(d.retryable for d in ref.defects
              if d.kind == scoring.INSUFFICIENT_EVIDENCE),
          "looking wider might find more")

    print("\n=== 7. Defect vocabulary is closed and routed ===")
    check("every defect type has a route",
          all(k in scoring.DEFECT_ROUTE for k in scoring.DEFECT_TYPES))
    check("every route names a real agent",
          set(scoring.DEFECT_ROUTE.values()) <= {"analyst", "researcher",
                                                 "synthesiser"})
    check("retryable is a subset of the vocabulary",
          set(scoring.RETRYABLE) <= set(scoring.DEFECT_TYPES))
    check("no-evidence is deliberately NOT retryable",
          scoring.NO_EVIDENCE not in scoring.RETRYABLE)
    check("an unknown defect kind routes nowhere rather than guessing",
          scoring.Defect("invented_kind", "x").route == "")

    print("\n=== 8. Revision is bounded ===")
    check("the revision cap is small", MAX_REVISIONS <= 3, f"{MAX_REVISIONS}")
    check("a clean run triggers no revision", needs_revision(a) is False,
          "no model call is spent when there is nothing to fix")
    check("a fabricated answer does trigger one", needs_revision(fab) is True)
    check("a no-evidence run triggers NO revision", needs_revision(none) is False,
          "retrying cannot invent documents")
    check("the revision plan groups defects by responsible agent",
          "analyst" in plan_revision(fab))
    check("revisions start at zero", a.revisions == 0)

    print("\n=== 9. Division guards ===")
    ev = verifier.verify([], "", synthesis_sources=set())
    empty = scoring.score(ev, [])
    check("scoring an empty run does not crash", empty.composite == 0.0)
    check("coverage of nothing is 0.0, not 1.0", empty.coverage == 0.0,
          "no work done must never look like perfect work")
    check("evidence depth of nothing is 0.0", empty.evidence_depth == 0.0)

    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 7: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
