"""The multi-agent graph: plan → research/analyse (fan-out) → verify → synthesise.

Shape, and why it is this shape:

    PLANNER            one SLM call   — decompose the question
        │
        ├── RESEARCHER + ANALYST      — one pair per sub-question, independent
        ├── RESEARCHER + ANALYST         (researcher: no model; analyst: LLM)
        └── RESEARCHER + ANALYST
        │
    VERIFIER           NO model       — count what is and is not sourced
        │
    SYNTHESISER        one LLM call   — combine, with globally renumbered citations

**Bounded by construction.** This is a directed acyclic graph with a fixed
number of stages and a capped fan-out (`AGENT_MAX_SUBQUESTIONS`, default 3).
There is no cycle and no retry loop, so it cannot spin. v1's analysis graph
*does* loop (analysis → critic → analysis) and needed an explicit revision cap;
this one removes the question by having no edge backwards.

**Concurrency is real but measured, not assumed.** The fan-out can run in
threads, and the researchers are genuinely parallel — retrieval is arithmetic.
The analysts are not, because one Ollama daemon serialises model calls, so their
"parallel" time is queueing. The index is read ONCE and shared read-only across
the fan-out, which is both a saving and a correctness property: every
sub-question is answered against the same corpus snapshot.

Set `AGENT_PARALLEL=0` to force serial execution and compare for yourself. The
default is on because it costs nothing when it does not help.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import retrieval
import storage as store
from engine import EXTRACTOR_MODEL, REASONER_MODEL

from . import (analyst, planner, researcher, revision, scoring,
               synthesiser, verifier)
from .base import Trace, invoke, text_of

PARALLEL = os.getenv("AGENT_PARALLEL", "1") != "0"
# Deliberately small. Each worker's analyst call queues on the same Ollama
# daemon, so more threads buy nothing past a point and cost memory.
MAX_WORKERS = int(os.getenv("AGENT_MAX_WORKERS", "3"))


def research(question: str, *, parallel: bool | None = None,
             max_subquestions: int | None = None,
             run_id: str | None = None,
             revise: bool = True) -> dict:
    """Run the full multi-agent pipeline over the stored corpus.

    Never raises. Every stage is wrapped, so a failing agent produces a trace
    entry and the run continues with what it has.
    """
    if parallel is None:
        parallel = PARALLEL
    n_sub = max_subquestions or planner.MAX_SUBQUESTIONS

    wall_t0 = time.perf_counter()
    trace = Trace()
    lock = threading.Lock()          # guards ONLY trace appends

    # Open the run record before any work, so a run that produces nothing still
    # leaves a trace. Wrapped: losing the measurement row must never fail a run.
    if run_id:
        try:
            store.begin_run(run_id, query=question, task_type="multi_agent")
        except Exception:
            pass

    index = store.chunk_stats()
    if not index["embedded"]:
        return {
            "question": question, "answer": "", "ready": False,
            "index": index, "trace": trace.as_dict(),
            "note": ("Nothing is indexed, so there is nothing to research. "
                     "Run `python -m index_corpus --limit 50` first."),
        }

    # ---- 1. PLAN ---------------------------------------------------------
    from engine import extractor_llm

    plan_step = trace.add(invoke(
        "planner", "planner",
        lambda: planner.parse(
            text_of(extractor_llm.invoke(planner.build_prompt(question, n_sub))),
            question, n_sub),
        model=EXTRACTOR_MODEL,
        note="decompose the question into independent sub-questions"))

    # A failed planner is survivable: research the question as asked. Losing the
    # decomposition is a degraded run, not a dead one.
    sub_questions = plan_step.output if plan_step.ok else [question]

    # ---- 2. FAN OUT: research + analyse ----------------------------------
    # One read of the index, shared read-only. Also guarantees every
    # sub-question is scored against the same corpus snapshot.
    rows = store.embedded_chunks(embedding_model=retrieval.expected_model())

    def one(sub_q: str):
        ev_step = invoke(
            f"researcher[{sub_q[:38]}]", "researcher",
            lambda: researcher.gather(sub_q, rows=rows),
            note="retrieve evidence from the corpus — no reasoning model")
        with lock:
            trace.add(ev_step)
        if not ev_step.ok or not ev_step.output.found:
            return sub_q, None, ev_step.output if ev_step.ok else None

        an_step = invoke(
            f"analyst[{sub_q[:38]}]", "analyst",
            lambda: analyst.answer(sub_q, ev_step.output.hits),
            model=REASONER_MODEL,
            note="answer this sub-question from its evidence only")
        with lock:
            trace.add(an_step)
        return sub_q, (an_step.output if an_step.ok else None), ev_step.output

    if parallel and len(sub_questions) > 1:
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS,
                                                len(sub_questions))) as pool:
            fanned = list(pool.map(one, sub_questions))
    else:
        fanned = [one(q) for q in sub_questions]

    sub_results = [(q, a) for q, a, _e in fanned]
    evidence = [e for _q, _a, e in fanned if e is not None]

    # ---- 3. SYNTHESISE ----------------------------------------------------
    findings, mapping, ordered = synthesiser.renumber(sub_results)
    answer_text = ""
    if findings:
        syn_step = trace.add(invoke(
            "synthesiser", "synthesiser",
            lambda: synthesiser.combine(question, findings),
            model=REASONER_MODEL,
            note="combine sub-answers; citations already renumbered globally"))
        if syn_step.ok:
            answer_text = syn_step.output

    # ---- 4. VERIFY (no model) --------------------------------------------
    # Runs LAST so it can judge the synthesis too, and is model-free so its
    # verdict does not depend on what a model felt like saying.
    ver_step = trace.add(invoke(
        "verifier", "verifier",
        lambda: verifier.verify(sub_results, answer_text,
                                synthesis_sources=set(mapping.keys())),
        note="deterministic sourcing check — calls no model"))
    verdict = ver_step.output if ver_step.ok else None

    # ---- 5. GRADE (no model) --------------------------------------------
    # Sprint 7. Deterministic: same run in, same score out. A score produced by
    # asking a model "how good was that?" is another generated paragraph, and a
    # quality-over-time chart built on one would be plotting noise.
    evaluation = None
    if verdict is not None:
        sc_step = trace.add(invoke(
            "scorer", "scorer",
            lambda: scoring.score(verdict, sub_results),
            note="deterministic grading - calls no model"))
        evaluation = sc_step.output if sc_step.ok else None

    # ---- 6. REVISE, ONCE, AND ONLY IF IT HELPS --------------------------
    # This adds the first backward edge in the graph, so boundedness stops
    # being structural: MAX_REVISIONS caps the passes, only retryable defects
    # trigger one, and a revision that does not raise the composite score is
    # DISCARDED. Without that last rule the loop is a random walk with a
    # hopeful name.
    if (revise and evaluation is not None
            and revision.needs_revision(evaluation)
            and evaluation.revisions < revision.MAX_REVISIONS):
        sub_results, revised_answer, revised_verdict, revised_eval = \
            revision.revise(
                question=question, sub_results=sub_results,
                evidence_rows=rows, verdict=verdict, evaluation=evaluation,
                trace=trace, reasoner_model=REASONER_MODEL)
        if revised_answer is not None:
            answer_text = revised_answer
            verdict = revised_verdict
            # Recompute the global citation map: the revision changed which
            # passages are cited, so the old map would mislabel them.
            _findings, mapping, ordered = synthesiser.renumber(sub_results)
        evaluation = revised_eval

    payload = {
        "run_id": run_id,
        "question": question,
        "answer": answer_text,
        "ready": True,
        "sub_questions": sub_questions,
        "citations": [c.as_dict() for c in ordered],
        "sub_answers": [
            {"question": q,
             "answered": a is not None and not a.refused,
             "refused": bool(a and a.refused),
             "text": (a.text if a else ""),
             "citations_used": len(a.used) if a else 0}
            for q, a in sub_results
        ],
        "evidence": [e.as_dict() for e in evidence],
        "verification": verdict.as_dict() if verdict else None,
        "evaluation": evaluation.as_dict() if evaluation else None,
        "index": index,
        "parallel": bool(parallel and len(sub_questions) > 1),
        "trace": trace.as_dict(),
        # Wall clock, not the sum of agent times — those differ whenever the
        # fan-out actually overlapped, and reporting only the sum would
        # overstate how long the user waited.
        "elapsed_s": round(time.perf_counter() - wall_t0, 1),
    }

    # Persist the trace. Returning it and keeping nothing is exactly the defect
    # migration 0004 fixed for run metrics; agent-level timing is what Sprint 7
    # will need, and it cannot be reconstructed later from nothing.
    if run_id:
        try:
            store.finish_agent_run(
                run_id,
                status=("done" if (verdict and verdict.answered) else "empty"),
                elapsed_s=payload["elapsed_s"],
                trace=payload["trace"],
                metrics={
                    "sub_questions": len(sub_questions),
                    "agents_run": trace.as_dict()["agents_run"],
                    "agents_failed": len(trace.failed),
                    "citations": len(ordered),
                    "parallel": payload["parallel"],
                    "outcome": verdict.outcome if verdict else "unknown",
                    "composite": (round(evaluation.composite, 3)
                                  if evaluation else None),
                    "revisions": evaluation.revisions if evaluation else 0,
                },
                answer=answer_text,
                citations=[c.as_dict() for c in ordered])
        except Exception:
            pass
        # The score is the thing this sprint exists to plot, so it gets its own
        # row rather than living only inside the run's JSON blob.
        if evaluation is not None:
            try:
                store.save_evaluation(run_id, evaluation.as_dict())
            except Exception:
                pass
    return payload
