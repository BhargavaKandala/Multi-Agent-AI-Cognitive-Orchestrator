"""Revision — send flawed work back to the agent that can fix it.

Sprint 6's graph was bounded because it had NO BACKWARD EDGE: a straight line
cannot spin. This sprint deliberately adds one, so boundedness stops being
structural and has to be enforced. Three independent limits do that:

  1. `MAX_REVISIONS` (default 1) caps total revision passes per run.
  2. Only defects in `scoring.RETRYABLE` trigger anything. A sub-question with
     no evidence anywhere in the corpus is not retryable — looking again cannot
     conjure documents that do not exist, and retrying it would burn a model
     call to reach the identical answer.
  3. A revision that does not improve the composite score is DISCARDED and the
     original kept. Without that, a revision can make things worse and the loop
     becomes a random walk dressed up as improvement.

Rule 3 is the one that matters most. "Revise on failure" is only a good idea if
you check afterwards that it helped — otherwise it is just another model call
with a hopeful name.

Each strategy here is a single extra pass, never a conversation. A model given
its own previous attempt plus a complaint tends to produce a longer version of
the same thing; giving it a sharper constraint works better and costs less.
"""
from __future__ import annotations

import os

from . import analyst, researcher, scoring, synthesiser, verifier
from .base import invoke

MAX_REVISIONS = int(os.getenv("AGENT_MAX_REVISIONS", "1"))

# When evidence was too thin, retrieve this many more passages on the retry.
# Modest on purpose: doubling the context would push the reasoner's window and
# silently truncate the tail, which loses the sources the answer was told to use.
WIDEN_BY = int(os.getenv("AGENT_WIDEN_BY", "4"))


def plan_revision(evaluation) -> dict[str, list]:
    """Which agents have retryable work, and what it is.

    Returns {agent_name: [defects]}, empty when nothing is worth retrying.
    """
    out: dict[str, list] = {}
    for d in evaluation.defects:
        if d.retryable and d.route:
            out.setdefault(d.route, []).append(d)
    return out


def needs_revision(evaluation) -> bool:
    return bool(plan_revision(evaluation))


def _widen_researcher(sub_q: str, rows: list, top_k: int):
    """Look wider for one sub-question whose evidence was too thin."""
    return researcher.gather(sub_q, rows=rows, top_k=top_k)


def revise(*, question: str, sub_results: list, evidence_rows: list,
           verdict, evaluation, trace, reasoner_model: str) -> tuple:
    """Attempt ONE revision pass. Returns (sub_results, answer, verdict, evaluation).

    Returns the ORIGINAL values unchanged if the revision did not improve the
    score. The caller does not need to know which happened — it only needs the
    better of the two, and `evaluation.revisions` records that an attempt was
    made either way.
    """
    plan = plan_revision(evaluation)
    if not plan:
        return sub_results, None, verdict, evaluation

    new_results = list(sub_results)

    # --- researcher: the evidence was too thin, so look wider -------------
    for d in plan.get("researcher", []):
        if not d.where:
            continue
        idx = next((i for i, (q, _a) in enumerate(new_results) if q == d.where),
                   None)
        if idx is None:
            continue
        wider = trace.add(invoke(
            f"researcher*[{d.where[:32]}]", "researcher",
            lambda q=d.where: _widen_researcher(
                q, evidence_rows, researcher.TOP_K + WIDEN_BY),
            note=f"revision: evidence was too thin, widened to "
                 f"{researcher.TOP_K + WIDEN_BY} passages"))
        if not wider.ok or not wider.output.found:
            continue
        again = trace.add(invoke(
            f"analyst*[{d.where[:32]}]", "analyst",
            lambda q=d.where, ev=wider.output: analyst.answer(q, ev.hits),
            model=reasoner_model,
            note="revision: answer again from the wider evidence"))
        if again.ok and again.output is not None:
            new_results[idx] = (d.where, again.output)

    # --- synthesiser: the combined answer was the problem ------------------
    # Re-synthesising is the cheapest possible revision (one call) and fixes the
    # two defects that are purely the synthesis's own fault: citing a source no
    # sub-answer supplied, and producing nothing from sub-answers that existed.
    findings, mapping, ordered = synthesiser.renumber(new_results)
    new_answer = None
    if findings:
        syn = trace.add(invoke(
            "synthesiser*", "synthesiser",
            lambda: synthesiser.combine(question, findings),
            model=reasoner_model,
            note="revision: combine again from the revised sub-answers"))
        if syn.ok:
            new_answer = syn.output

    if new_answer is None:
        return sub_results, None, verdict, evaluation

    # --- re-grade, and keep the revision ONLY if it actually helped --------
    new_verdict = verifier.verify(new_results, new_answer,
                                  synthesis_sources=set(mapping.keys()))
    new_eval = scoring.score(new_verdict, new_results,
                             revisions=evaluation.revisions + 1)

    if new_eval.composite > evaluation.composite:
        return new_results, new_answer, new_verdict, new_eval

    # Worse or equal: discard it. The original stands, but the attempt is
    # recorded so the revision count never silently under-reports effort.
    evaluation.revisions += 1
    return sub_results, None, verdict, evaluation
