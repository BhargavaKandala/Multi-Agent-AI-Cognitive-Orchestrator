"""Analyst — answer one sub-question from the evidence the researcher found.

Runs on the LLM (the 8B), per v1's measured allocation: the 3B over-flags and
under-reasons on this task, while planning and extraction are where it wins.

This agent deliberately reuses `retrieval.rag` rather than writing its own
prompt and its own citation handling. There must be exactly one place in this
codebase that decides what a valid citation is. Two implementations of that rule
would eventually disagree, and the disagreement would be invisible.
"""
from __future__ import annotations

import retrieval
from engine import reason

from .base import text_of


def answer(question: str, hits) -> retrieval.Answer | None:
    """Answer one sub-question from its evidence.

    Returns None when there is no evidence at all — which is different from a
    refusal. No evidence means the corpus has nothing on this sub-question;
    a refusal means the model was shown passages and judged them insufficient.
    Collapsing the two would hide which of the system's parts came up short.
    """
    ctx = retrieval.build_context(hits)
    if ctx.is_empty:
        return None
    raw = reason(retrieval.build_prompt(question, ctx))
    return retrieval.validate(text_of(raw), ctx)
