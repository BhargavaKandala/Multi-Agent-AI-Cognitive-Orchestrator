"""Print a ratification worksheet: what to read, and what to decide.

    python -m evalset.review              # every question
    python -m evalset.review --unratified # only the ones still to decide
    python -m evalset.review --md > review.md

Ratification is the standing blocker on every improvement claim in this
project, and it is reading and judgement rather than code — so the least
useful thing to do is leave it as "go and read the JSON". This renders the
questions, their expectations, the answer the system actually gave, and the
three decisions each question needs.

Generated from `data/evalset_v1.json` and the saved baseline, never duplicated
from them, so this cannot drift out of step with what is actually scored.

WHAT RATIFYING A QUESTION MEANS. Three separate judgements:

  1. Is this worth being able to answer? A question nobody cares about still
     costs a model call on every run and still moves the score.
  2. Are the listed expectations REQUIRED for a correct answer, or merely one
     way of phrasing one? This is where drafted sets go wrong, and it already
     went wrong once here: an expectation demanded "University Grants
     Commission" and scored a correct answer saying "UGC" as a miss.
  3. For a `must_refuse` question only: can the corpus genuinely NOT answer it?
     If a later ingest added the material, the question has become wrong and
     must be retired rather than kept as a refusal test.

Setting `ratified: true` is a claim that all three hold. The runner withholds
the headline score until every question carries it.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

from . import diagnose, freeze, schema


def wrap(text: str, width: int = 74, indent: str = "      ") -> str:
    out, line = [], ""
    for word in (text or "").split():
        if len(line) + len(word) + 1 > width:
            out.append(indent + line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        out.append(indent + line)
    return "\n".join(out)


def render(es, outcomes: dict, note: str, *, only_unratified: bool,
           markdown: bool) -> str:
    lines: list[str] = []
    add = lines.append
    h1, h2, code = ("# ", "## ", "`") if markdown else ("", "  ", "")

    add(f"{h1}Ratification worksheet — {es.version}")
    add("")
    add(f"fingerprint: {code}{freeze.fingerprint(es)}{code}")
    add(f"outcomes:    {note}")
    add(f"status:      {len(es.ratified)} of {len(es.questions)} ratified")
    add("")
    add("For each question decide: (1) is it worth answering, (2) are the")
    add("expectations required rather than one phrasing of many, (3) for")
    add("refusal questions, can the corpus genuinely not answer it.")
    add("Then set `ratified: true` in data/evalset_v1.json.")
    add("")

    questions = es.unratified if only_unratified else es.questions
    for i, q in enumerate(questions, 1):
        r = outcomes.get(q.qid, {})
        verdict = ""
        if r:
            if q.must_refuse:
                verdict = "DECLINED (correct)" if r.get("passed") \
                    else "ANSWERED — fabrication"
            else:
                verdict = "passed" if r.get("passed") else "FAILED"

        add(f"{h2}{i}. {q.qid}" + (f"  [{verdict}]" if verdict else ""))
        add("")
        add(f"   Q: {q.question}")
        add("")
        if q.must_refuse:
            add("   MUST BE DECLINED — the corpus should not be able to "
                "answer this.")
            add("   Decide: is that still true?")
        else:
            add("   Must contain:")
            for e in q.expect_entities:
                add(f"     - entity:  {e}")
            for f in q.expect_figures:
                add(f"     - figure:  {f:g}")
            for ph in q.expect_phrases:
                add(f"     - phrase:  {ph}")
        add("")

        if r.get("answer"):
            add("   What the system said:")
            add(wrap(r["answer"]))
            if r.get("answer_truncated"):
                add("      [...truncated]")
        elif r:
            add("   What the system said: (not recorded — re-run to capture)")
        if r and not r.get("passed") and not q.must_refuse:
            miss = (r.get("missing_entities", []) + r.get("missing_phrases", [])
                    + [f"{x:g}" for x in r.get("missing_figures", [])])
            if miss:
                add(f"   Scored a miss on: {miss}")
            # Whether a failure is the question's fault or the system's is the
            # crux of judgement 2, so the attribution belongs right here.
            cause = diagnose.SUPPORT_TEXT.get(q.qid)
            if cause:
                add(f"   Supporting text searched for: {cause!r} "
                    "(see `python -m evalset.diagnose --failed-only`)")
        if r.get("citations") == 0 and r.get("passed") and not q.must_refuse:
            add("   NOTE: passed while citing nothing. Decide whether a pass "
                "should require citations.")
        add("")
        add(f"   Why it is here: {q.note}" if q.note else "")
        add("")

    if not questions:
        add("Nothing to review — every question is ratified.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ratification worksheet.")
    ap.add_argument("--unratified", action="store_true",
                    help="only questions still awaiting a decision")
    ap.add_argument("--md", action="store_true", help="markdown headings")
    ap.add_argument("--baseline", default=None)
    args = ap.parse_args(argv)

    es = schema.load()
    outcomes, note = diagnose.load_outcomes(
        pathlib.Path(args.baseline) if args.baseline
        else diagnose.DEFAULT_BASELINE, es)
    print(render(es, outcomes, note, only_unratified=args.unratified,
                 markdown=args.md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
