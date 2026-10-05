"""Planner — break one research question into independent sub-questions.

Runs on the SLM. The measured allocation from v1 holds: the 3B is used for
planning because it was tested against the 8B and was both faster (3.0s vs 5.8s
median) AND better — the larger model fragmented topics into generic terms where
the smaller one kept them whole.

Why decompose at all: sub-questions are researched against the already-indexed
corpus, which costs seconds rather than the ~150s a fresh web document costs to
analyse. That is what makes a multi-agent fan-out affordable here. Decomposing a
question into sub-questions that each triggered a full web run would make the
system slower, not more capable.

The output is deliberately small. Three sub-questions researched well beat eight
researched thinly, and every extra sub-question costs a model call on a
CPU-pinned machine.
"""
from __future__ import annotations

import os
import re

MAX_SUBQUESTIONS = int(os.getenv("AGENT_MAX_SUBQUESTIONS", "3"))

_PROMPT = """Break this research question into at most {n} smaller questions that
could each be answered independently from a document archive.

Rules:
- One question per line. No numbering, no bullets, no preamble.
- Each must be answerable on its own, without the others.
- Keep the wording concrete and searchable. Use the names and terms in the
  original question rather than generic paraphrases.
- If the question is already simple and single-part, return it unchanged as the
  only line.

QUESTION
{question}

SUB-QUESTIONS"""


def build_prompt(question: str, n: int = MAX_SUBQUESTIONS) -> str:
    return _PROMPT.format(n=n, question=question)


def parse(raw: str, question: str, n: int = MAX_SUBQUESTIONS) -> list[str]:
    """Turn the model's reply into a clean list. Deterministic.

    Parsing is separated from the call so it can be tested without a model, and
    so a malformed reply degrades to the original question rather than to an
    empty plan. An empty plan would make the whole run silently produce nothing.
    """
    lines = []
    for line in (raw or "").splitlines():
        s = line.strip()
        if not s:
            continue
        # Strip list markers the model was told not to use but sometimes does.
        s = re.sub(r"^[\-\*•]\s*", "", s)
        s = re.sub(r"^\d+[\.\)]\s*", "", s)
        s = s.strip()
        # Drop the model restating the instruction or labelling its output.
        low = s.lower()
        if low.startswith(("sub-question", "subquestion", "here are",
                           "question:", "answer:")):
            continue
        if len(s) < 12:                 # too short to be a real question
            continue
        if s not in lines:
            lines.append(s)
        if len(lines) >= n:
            break
    # The honest fallback: research the question as asked.
    return lines or [question.strip()]
