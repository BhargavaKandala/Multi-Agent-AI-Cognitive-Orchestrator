"""Run the frozen evaluation set against the corpus.

    python -m evalset.run --check            # validate the set, call nothing
    python -m evalset.run                    # ask every question
    python -m evalset.run --limit 3          # the first few, for a smoke test
    python -m evalset.run --out results.json # keep the result for comparison

`--check` exists because the set is the thing most likely to be wrong, and
finding that out should not cost twenty model calls.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

from . import freeze, schema, score

# One client for the whole run: constructing it imports the app and opens a
# database connection, which should happen once rather than per question.
_CLIENT = None


def _ask(question: str) -> tuple[str, dict]:
    """Ask one question over the stored corpus via the PRODUCTION endpoint.

    Calls `/api/ask` in-process rather than reimplementing retrieval. The
    reason is a mistake already made once in this project: the fine-tuning
    baseline was measured through a hand-rolled call path instead of the real
    one and reported 0% schema validity, which would have made any fine-tune
    look like a breakthrough. A harness that does not exercise the production
    path measures the harness.

    Imported here, not at module import, so `--check` needs no database, no
    model and no web framework.
    """
    from fastapi.testclient import TestClient

    import api

    global _CLIENT
    if _CLIENT is None:
        _CLIENT = TestClient(api.app)

    started = time.time()
    resp = _CLIENT.post("/api/ask", json={"question": question})
    elapsed = time.time() - started
    if resp.status_code != 200:
        raise RuntimeError(f"/api/ask returned {resp.status_code}: "
                           f"{resp.text[:200]}")
    out = resp.json()
    meta = {
        "seconds": round(elapsed, 1),
        "citations": len(out.get("citations") or []),
        "invalid_citations": len(out.get("invalid_citations") or []),
        "retrieved": out.get("retrieved"),
        # The endpoint's own verdict, which is authoritative over any guess
        # made by reading the text.
        "refused": bool(out.get("refused")),
    }
    return out.get("answer", "") or "", meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the frozen evaluation set.")
    ap.add_argument("--path", default=None, help="evaluation set JSON")
    ap.add_argument("--check", action="store_true",
                    help="validate the set and exit without asking anything")
    ap.add_argument("--limit", type=int, default=0,
                    help="ask only the first N questions")
    ap.add_argument("--out", default=None, help="write the result as JSON")
    args = ap.parse_args(argv)

    try:
        es = schema.load(args.path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"the evaluation set is not usable: {exc}")
        return 2

    fp = freeze.fingerprint(es)
    print(f"  evaluation set : {es.version}")
    print(f"  fingerprint    : {fp}")
    print(f"  questions      : {len(es.questions)} "
          f"({len(es.refusal_questions)} of them must be declined)")
    print(f"  ratified       : {len(es.ratified)} of {len(es.questions)}")

    if not es.fully_ratified:
        print()
        print("  NOT FULLY RATIFIED — the headline score will be withheld.")
        print("  Per-question detail is still reported; that is what makes")
        print("  ratification possible. Set `ratified: true` once each")
        print("  question and its expectations have been read and agreed.")

    if args.check:
        print("\n  --check: the set loads and is internally consistent. "
              "Nothing was asked.")
        return 0

    questions = es.questions[:args.limit] if args.limit else es.questions
    print(f"\n  asking {len(questions)} question(s) over the stored corpus\n")

    results: list[score.QuestionResult] = []
    meta_by_qid: dict[str, dict] = {}
    for i, q in enumerate(questions, 1):
        label = "decline" if q.must_refuse else "answer "
        print(f"  [{i}/{len(questions)}] {label} {q.qid}")
        try:
            answer, meta = _ask(q.question)
        except Exception as exc:                  # noqa: BLE001
            # A failure to ask is not a wrong answer, and recording it as one
            # would blame the system for a broken harness.
            print(f"      HARNESS FAILURE, not scored: {type(exc).__name__}: "
                  f"{str(exc)[:120]}")
            continue
        r = score.score_answer(q, answer, refused=meta["refused"],
                               citations=meta["citations"])
        results.append(r)
        meta_by_qid[q.qid] = meta
        mark = "pass" if r.passed else "FAIL"
        print(f"      {mark}  {r.reason}  ({meta['seconds']}s, "
              f"{meta['citations']} citations)")
        if not r.passed:
            if r.missing_entities:
                print(f"        missing entities: {r.missing_entities}")
            if r.missing_figures:
                print(f"        missing figures : {r.missing_figures}")
            if r.missing_phrases:
                print(f"        missing phrases : {r.missing_phrases}")

    agg = score.aggregate(results, fully_ratified=es.fully_ratified,
                          expected_qids=[q.qid for q in questions])
    agg["evalset_fingerprint"] = fp
    agg["evalset_version"] = es.version
    agg["timings"] = meta_by_qid

    print()
    print("=" * 62)
    print(f"  questions scored      : {agg['questions']}"
          f" of {agg['questions_in_set']}")
    if agg.get("coverage_warning"):
        print(f"  INCOMPLETE RUN        : {agg['coverage_warning']}")
    print(f"  passed                : {agg['passed']}")
    print(f"  answerable passed     : {agg['answerable_passed']} "
          f"of {agg['answerable']}")
    print(f"  declined correctly    : {agg['refusals_correct']} "
          f"of {agg['refusal_questions']}")
    print(f"  FABRICATIONS          : {agg['fabrications']}"
          "   <- answered what it cannot know")
    print(f"  safe misses           : {agg['safe_misses']}"
          "   <- declined something answerable")
    print(f"  ungrounded passes     : {agg['ungrounded_passes']}"
          "   <- met expectations but cited nothing")
    if agg["ungrounded_pass_ids"]:
        print(f"      {agg['ungrounded_pass_ids']}")
    if agg["score"] is None:
        print(f"\n  score WITHHELD: {agg['score_withheld']}")
        if "provisional_pass_rate" in agg:
            print(f"  provisional pass rate (NOT a result): "
                  f"{agg['provisional_pass_rate']}")
    else:
        print(f"\n  score: {agg['score']}")

    if args.out:
        p = pathlib.Path(args.out)
        p.write_text(json.dumps(agg, indent=2), encoding="utf-8")
        print(f"\n  written to {p} — carries the fingerprint, so a later run "
              "can be compared to it safely")
    return 0


if __name__ == "__main__":
    sys.exit(main())
