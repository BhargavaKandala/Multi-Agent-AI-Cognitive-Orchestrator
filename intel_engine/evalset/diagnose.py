"""Attribute a failed evaluation question to RETRIEVAL or to the PROMPT.

    python -m evalset.diagnose                     # every answerable question
    python -m evalset.diagnose --qid pm-poshan-expansion

These two causes have opposite fixes, so guessing between them is not good
enough:

  * the answer-bearing passage never reaches the model -> RETRIEVAL. Safe to
    work on: ranking, `top_k`, `alpha`, chunking.
  * the passage IS retrieved and the model declines anyway -> PROMPT. NOT safe
    to work on casually. Loosening a refusal instruction is the change most
    likely to turn safe misses into fabrications, and the committed baseline
    (`data/eval_baseline_v1.json`: 0 fabrications, 0 wrong answers) is what
    would be traded away.

HOW TO ASK THE QUESTION CORRECTLY, because two earlier attempts got it wrong
and reached opposite conclusions:

  1. Looking for the expected ANSWER terms inside the retrieved passages is
     wrong. A question about "Class VI and the three-language policy" expects
     "Supreme Court" in the answer, but those words need not appear in the
     passage that supports it. That probe reported a retrieval failure for a
     passage that was in fact ranked #1.
  2. The ranked results carry `chunk_uid`, not `chunk_id`. Matching on the
     wrong attribute silently compares against None and reports that nothing
     ranked at all — including when the full index was requested, which should
     have been the signal that the probe was broken rather than retrieval.

So this locates the passage by the text that answers the question, then asks
where THAT passage ranks. No model is called: this reports whether the model
was ever shown the material, not what it did with it.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

from sqlalchemy import text

import retrieval
import storage as store
from storage.db import engine

from . import freeze, schema

# Per-question outcomes from the last full run. Without them this tool can say
# whether the model was SHOWN the material but not what it did with it — and an
# earlier version therefore reported "the model declined anyway" for six
# questions that had answered correctly. Retrieval reaching the passage is only
# a problem when the question also failed.
DEFAULT_BASELINE = (pathlib.Path(__file__).parent.parent
                    / "data" / "eval_baseline_v1.json")

# Production defaults from `AskRequest`, so the verdict reflects the real call.
TOP_K = 6
ALPHA = 0.7

# The text that identifies the answer-bearing passage for each question. This
# is a SEPARATE judgement from the question's expectations: expectations say
# what a correct answer must contain, these say where the support lives.
# Unlisted questions are reported as undiagnosable rather than guessed at.
SUPPORT_TEXT = {
    "ugc-equity-2026-status": "promotion of equity",
    "ugc-equity-purpose": "caste",
    "ugc-equity-stay": "reconsider",
    "three-language-class-six": "three-language",
    "pm-poshan-expansion": "Maharashtra",
    "nep-2020-focus": "foundational",
    "nep-2020-scope": "higher education",
    "ministry-responsible": "Ministry of Education",
    "saksham-model": "SAKSHAM",
    "madhya-pradesh-presence": "Madhya Pradesh",
}


def supporting_uids(needle: str) -> set[str]:
    """Chunks whose text contains `needle`, by chunk_uid."""
    with engine().connect() as conn:
        return {r[0] for r in conn.execute(
            text("SELECT chunk_uid FROM chunks WHERE text ILIKE :p"),
            {"p": f"%{needle}%"})}


def load_outcomes(path: pathlib.Path, evalset) -> tuple[dict, str]:
    """Per-question pass/fail from a saved run, or empty when unusable.

    Refuses a baseline scored on a DIFFERENT set of questions, reusing the
    same fingerprint check the runner uses — a verdict built on outcomes from
    other questions would be worse than no verdict.
    """
    if not path.exists():
        return {}, f"no baseline at {path.name}; outcomes unknown"
    saved = json.loads(path.read_text(encoding="utf-8"))
    ok, why = freeze.comparable(
        saved, {"evalset_fingerprint": freeze.fingerprint(evalset)})
    if not ok:
        return {}, f"baseline not usable: {why}"
    return ({r["qid"]: r for r in saved.get("results", [])},
            f"outcomes from {path.name} ({saved.get('evalset_fingerprint')})")


def verdict_for(best_rank: int | None, *, top_k: int,
                passed: bool | None) -> tuple[str, str]:
    """Attribute an outcome, given where the support ranked. Pure.

    Separated out so the attribution logic can be tested without a database,
    an index or a model — the three things that made the earlier ad-hoc probes
    hard to check, and they were wrong twice.

    `passed is None` means no recorded outcome. That is reported as
    undetermined rather than assumed to be a failure: retrieval reaching the
    passage is only a problem when the question also failed, and an earlier
    version of this tool asserted "the model declined anyway" for six
    questions that had answered correctly.
    """
    shown = best_rank is not None and best_rank <= top_k
    if best_rank is None:
        return "retrieval", "the supporting passage was not ranked at all"
    if not shown:
        return "retrieval", (
            f"the supporting passage ranked #{best_rank}, outside "
            f"top_k={top_k}, so the model never saw it")
    if passed is True:
        return "ok", (f"supporting passage ranked #{best_rank} and the "
                      "question passed; nothing to attribute")
    if passed is None:
        return "retrieval_ok", (
            f"the supporting passage ranked #{best_rank}, inside top_k={top_k}, "
            "so the model was shown it — but no recorded outcome says whether "
            "it answered, so the cause cannot be attributed")
    return "prompt", (
        f"the supporting passage ranked #{best_rank}, inside top_k={top_k}, so "
        "the model was shown it and failed anyway")


def diagnose_one(question, rows, *, outcomes: dict | None = None,
                 top_k: int = TOP_K, alpha: float = ALPHA) -> dict:
    needle = SUPPORT_TEXT.get(question.qid)
    if not needle:
        return {"qid": question.qid, "verdict": "undiagnosable",
                "why": "no supporting text registered in SUPPORT_TEXT; "
                       "guessing which passage should support it would make "
                       "the verdict meaningless"}

    uids = supporting_uids(needle)
    if not uids:
        # The corpus cannot support the question. The QUESTION is wrong, or it
        # has become wrong since it was written — not the system.
        return {"qid": question.qid, "verdict": "no_support_in_corpus",
                "needle": needle,
                "why": f"no chunk contains {needle!r}, so there is nothing to "
                       "retrieve; review the question rather than the system"}

    qvec = retrieval.embed_one(question.question).vector
    ranked = retrieval.rank(question.question, rows, limit=len(rows),
                            alpha=alpha, query_vector=qvec)
    ranks = [i for i, h in enumerate(ranked, 1) if h.chunk_uid in uids]
    best = min(ranks) if ranks else None
    shown = best is not None and best <= top_k

    outcome = (outcomes or {}).get(question.qid)
    passed = outcome.get("passed") if outcome else None
    verdict, why = verdict_for(best, top_k=top_k, passed=passed)

    return {"qid": question.qid, "verdict": verdict, "why": why,
            "needle": needle, "best_rank": best, "passed": passed,
            "supporting_chunks": len(uids), "within_top_k": shown}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Retrieval or prompt?")
    ap.add_argument("--qid", default=None, help="diagnose one question")
    ap.add_argument("--top-k", type=int, default=TOP_K)
    ap.add_argument("--alpha", type=float, default=ALPHA)
    ap.add_argument("--baseline", default=None,
                    help="saved run supplying per-question outcomes")
    ap.add_argument("--failed-only", action="store_true",
                    help="only questions the baseline records as failing")
    args = ap.parse_args(argv)

    es = schema.load()
    questions = [q for q in es.questions if not q.must_refuse]
    if args.qid:
        questions = [q for q in questions if q.qid == args.qid]
        if not questions:
            print(f"no answerable question with qid {args.qid!r}")
            return 2

    outcomes, note = load_outcomes(
        pathlib.Path(args.baseline) if args.baseline else DEFAULT_BASELINE, es)
    if args.failed_only:
        if not outcomes:
            print(f"  --failed-only needs recorded outcomes, and {note}")
            return 2
        questions = [q for q in questions
                     if outcomes.get(q.qid, {}).get("passed") is False]
        if not questions:
            print(f"  nothing to diagnose: {note} records no failures")
            return 0

    rows = store.embedded_chunks(embedding_model=retrieval.expected_model())
    print(f"  {len(rows)} embedded chunks | top_k={args.top_k} "
          f"alpha={args.alpha}")
    print(f"  {note}\n")

    tally: dict[str, int] = {}
    for q in questions:
        d = diagnose_one(q, rows, outcomes=outcomes,
                         top_k=args.top_k, alpha=args.alpha)
        tally[d["verdict"]] = tally.get(d["verdict"], 0) + 1
        rank = f"#{d['best_rank']}" if d.get("best_rank") else "-"
        print(f"  {d['verdict']:<20} {rank:>5}  {d['qid']}")
        print(f"       {d['why']}")

    print("\n  " + "  ".join(f"{k}={v}" for k, v in sorted(tally.items())))
    if tally.get("prompt"):
        print("\n  'prompt' means the material WAS retrieved and the model")
        print("  declined. Do not loosen the refusal instruction without the")
        print("  evaluation set ratified: the baseline it would risk is 0")
        print("  fabrications and 0 wrong answers.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
