"""Sprint 6 — the multi-agent architecture.

NO TEST CALLS A MODEL. Every agent is exercised with fixture inputs, and the
graph-level properties the sprint promises — failure isolation, bounded
execution, concurrency safety, no shared mutable state — are all testable
without inference, which is the only way they can be tested reliably.
"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import retrieval  # noqa: E402
from agents import base, planner, synthesiser, verifier  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


def _hit(uid, doc, text, title="T", src="UGC", tier=1, score=0.9):
    return retrieval.Hit(chunk_uid=uid, document_id=doc, ordinal=0, text=text,
                         score=score, title=title, url=f"http://x/{doc}",
                         source_name=src, authority_tier=tier)


def main() -> int:
    print("=== 1. Agent failure isolation ===")
    ok = base.invoke("good", "analyst", lambda: "done")
    check("a successful agent reports ok with its output",
          ok.ok and ok.output == "done")
    check("timing is recorded", ok.elapsed_s >= 0 and ok.started_at)

    bad = base.invoke("bad", "analyst", lambda: 1 / 0)
    check("a FAILING agent does not raise", bad.ok is False,
          "an unguarded exception once left a run spinning forever")
    check("the failure is described, not swallowed",
          "ZeroDivisionError" in (bad.error or ""))
    check("a failed agent still produces a trace entry",
          bad.as_dict()["ok"] is False and bad.as_dict()["error"])
    check("output is kept out of the trace payload",
          "output" not in ok.as_dict(),
          "it can be large; each caller decides what to publish")

    print("\n=== 2. Trace accounting ===")
    tr = base.Trace()
    tr.add(base.invoke("a", "planner", lambda: 1))
    tr.add(base.invoke("b", "analyst", lambda: 2))
    tr.add(base.invoke("c", "analyst", lambda: 1 / 0))
    d = tr.as_dict()
    check("every step is recorded", d["agents_run"] == 3)
    check("failures are counted separately", d["agents_failed"] == 1)
    check("time is attributed per role",
          set(d["seconds_by_role"]) == {"planner", "analyst"})
    check("the trace distinguishes agent-time from wall-clock",
          "agent_seconds_total" in d,
          "summing concurrent agents would overstate how long the run took")

    print("\n=== 3. Planner parsing (deterministic) ===")
    p = planner.parse
    check("one question per line is parsed",
          len(p("What is the budget for schools this year?\n"
                "Which body regulates universities here?", "orig")) == 2)
    check("numbering is stripped",
          p("1. What is the budget for schools?", "orig")[0]
          == "What is the budget for schools?")
    check("bullets are stripped",
          p("- What is the budget for schools?", "orig")[0]
          == "What is the budget for schools?")
    check("model preamble is dropped",
          p("Here are the sub-questions:\nWhat is the budget for schools?",
            "orig") == ["What is the budget for schools?"])
    check("duplicates are removed",
          len(p("What is the budget for schools?\nWhat is the budget for schools?",
                "orig")) == 1)
    check("the fan-out cap is enforced",
          len(p("\n".join(f"What is question number {i} about funding?"
                          for i in range(9)), "orig", 3)) == 3,
          "each sub-question costs a reasoning call")
    check("an EMPTY reply falls back to the original question",
          p("", "the original question") == ["the original question"],
          "an empty plan would make the run silently produce nothing")
    check("a junk reply falls back too",
          p("ok\nsure\nyes", "the original question") == ["the original question"])

    print("\n=== 4. Citation renumbering across sub-answers ===")
    # Two sub-answers that both numbered their own first source [1].
    c1 = retrieval.build_context([_hit("u1", 11, "Funding rose to five percent.")])
    c2 = retrieval.build_context([_hit("u2", 22, "Enrolment fell last year.")])
    a1 = retrieval.validate("Funding rose [1].", c1)
    a2 = retrieval.validate("Enrolment fell [1].", c2)

    findings, mapping, ordered = synthesiser.renumber([("q1", a1), ("q2", a2)])
    check("two sub-answers both using [1] are renumbered apart",
          len(mapping) == 2 and set(mapping) == {1, 2},
          "unrenumbered, the final answer's citations point at wrong sources")
    check("the renumbered findings contain both numbers",
          "[1]" in findings and "[2]" in findings)
    check("renumbering maps to the right documents",
          mapping[1].document_id == 11 and mapping[2].document_id == 22)
    check("the citation order is returned for display", len(ordered) == 2)

    # The same passage cited by two sub-answers must collapse to ONE number.
    c3 = retrieval.build_context([_hit("same", 33, "A shared passage of text.")])
    c4 = retrieval.build_context([_hit("same", 33, "A shared passage of text.")])
    a3 = retrieval.validate("Claim one [1].", c3)
    a4 = retrieval.validate("Claim two [1].", c4)
    _f, m2, _o = synthesiser.renumber([("q", a3), ("q2", a4)])
    check("one passage cited twice collapses to a single number",
          len(m2) == 1,
          "otherwise one source is presented as if it were two")

    check("refused sub-answers contribute no citations",
          synthesiser.renumber([("q", retrieval.validate(
              f"{retrieval.REFUSAL_MARKER}\nnothing here", c1))])[1] == {},
          "a refusal is not evidence")
    check("no sub-answers produces empty findings",
          synthesiser.renumber([])[0] == "")

    print("\n=== 5. Verifier is deterministic and calls no model ===")
    v = verifier.verify([("q1", a1), ("q2", a2)], "Funding rose [1] and fell [2].",
                        synthesis_sources={1, 2})
    check("a fully-cited answer is reported grounded", v.grounded is True)
    check("sub-answers are counted", v.sub_answers == 2)
    check("citations are counted", v.total_citations == 2)

    bad_syn = verifier.verify([("q1", a1)],
                              "Funding rose [1]. Enrolment definitely collapsed "
                              "everywhere across the whole country.",
                              synthesis_sources={1})
    check("an UNCITED assertion is caught", len(bad_syn.uncited_sentences) == 1,
          bad_syn.uncited_sentences[0][:60] if bad_syn.uncited_sentences else "")
    check("that answer is not grounded", bad_syn.grounded is False)

    invented = verifier.verify([("q1", a1)], "Something claimed here [9].",
                               synthesis_sources={1})
    check("a synthesis citing a source no sub-answer gave is caught",
          invented.unknown_sources_in_synthesis == [9],
          "the synthesis invented provenance")

    fab = retrieval.validate("Claim [7].", c1)
    fab_v = verifier.verify([("q", fab)], "", synthesis_sources=set())
    check("a fabricated citation inside a sub-answer is caught",
          fab_v.invalid_citations == [7])

    none_v = verifier.verify([("q", None)], "", synthesis_sources=set())
    check("a sub-question with NO evidence is distinguished from a refusal",
          none_v.no_evidence == 1 and none_v.refused == 0,
          "a data gap is not a reasoning failure")

    ref_v = verifier.verify(
        [("q", retrieval.validate(f"{retrieval.REFUSAL_MARKER}\nno", c1))],
        "", synthesis_sources=set())
    check("a refusal is counted as a refusal", ref_v.refused == 1)

    check("every verdict states it is about sourcing, not truth",
          "NOT about truth" in v.as_dict()["claim"])

    # Regression: the first real run reported grounded=True for a run that
    # answered nothing, because an empty answer trivially has no bad citations.
    nothing = verifier.verify(
        [("q", retrieval.validate(f"{retrieval.REFUSAL_MARKER}\nno", c1))],
        "", synthesis_sources=set())
    check("a run that answered NOTHING is not reported grounded",
          nothing.grounded is False,
          "three refusals and zero citations once reported grounded=True")
    check("'answered' is reported separately from 'grounded'",
          nothing.answered is False and "answered" in nothing.as_dict())
    check("the outcome names what happened without inference",
          nothing.outcome == "evidence_insufficient", nothing.outcome)
    check("a real grounded answer still reports grounded",
          v.grounded is True and v.outcome == "grounded")
    check("no evidence at all is distinguished from insufficient evidence",
          verifier.verify([("q", None)], "", synthesis_sources=set()).outcome
          == "no_evidence_in_corpus")
    check("warnings are human-readable", all(isinstance(w, str) for w in bad_syn.warnings))

    short = verifier.uncited_assertions("Yes. No. Maybe so.")
    check("short fragments are not treated as assertions", short == [],
          "headings and list labels would otherwise be flagged")

    print("\n=== 6. Concurrency safety ===")
    # The only shared mutable state in the graph is the trace, guarded by a lock.
    tr2 = base.Trace()
    lock = threading.Lock()
    errors: list = []

    def worker(i):
        try:
            for _ in range(40):
                r = base.invoke(f"w{i}", "researcher", lambda: i)
                with lock:
                    tr2.add(r)
        except Exception as exc:                               # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    check("concurrent trace appends lose nothing",
          len(tr2.entries) == 240, f"{len(tr2.entries)} of 240")
    check("concurrent agents raise nothing", errors == [])
    check("every concurrent result is intact",
          all(e.ok for e in tr2.entries))

    print("\n=== 7. Bounded execution ===")
    # The graph is a DAG with a capped fan-out; there is no backward edge, so
    # boundedness is structural rather than enforced by a counter.
    import agents.graph as g
    src = Path(g.__file__).read_text(encoding="utf-8")
    check("the graph has no retry or revision loop",
          "while " not in src and "add_conditional_edges" not in src,
          "v1's analysis graph loops and needs a cap; this one has no back edge")
    check("the fan-out is capped", planner.MAX_SUBQUESTIONS <= 5,
          f"AGENT_MAX_SUBQUESTIONS={planner.MAX_SUBQUESTIONS}")
    check("the worker pool is bounded", g.MAX_WORKERS <= 8,
          f"AGENT_MAX_WORKERS={g.MAX_WORKERS}")

    # A slow agent must not be able to extend a run indefinitely via the wrapper.
    t0 = time.perf_counter()
    base.invoke("slow", "analyst", lambda: time.sleep(0.05))
    check("the wrapper adds no retry on top of an agent call",
          time.perf_counter() - t0 < 0.5,
          "one call in, one call out")

    print("\n=== 8. Agent roles and model allocation ===")
    import agents.researcher as rsrch
    rsrc_src = Path(rsrch.__file__).read_text(encoding="utf-8")
    ver_src = Path(verifier.__file__).read_text(encoding="utf-8")
    check("the RESEARCHER calls no reasoning model",
          "reason(" not in rsrc_src and "llm" not in rsrc_src.lower(),
          "relevance must not drift between runs")
    check("the VERIFIER calls no model",
          "reason(" not in ver_src and "llm" not in ver_src.lower(),
          "what counts as well-sourced must not itself be a guess")
    check("the planner targets the SLM, the analyst the LLM",
          "SLM" in Path(planner.__file__).read_text(encoding="utf-8"),
          "v1 measured the 3B faster AND better at planning")

    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 6: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
