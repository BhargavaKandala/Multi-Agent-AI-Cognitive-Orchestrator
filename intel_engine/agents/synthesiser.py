"""Synthesiser — combine the sub-answers into one answer.

Runs on the LLM (the 8B), per v1's measured allocation: prose quality is where
the larger model actually earns its time.

The hard part is citation continuity. Each sub-answer numbered its own passages
from 1, so three sub-answers all have a `[1]` meaning three different documents.
Handing those to the model unchanged guarantees that the final answer's
citations point at the wrong sources — and they would still *look* valid, which
is the worst kind of wrong in this system.

So numbers are **renumbered globally before the model sees them**, by chunk
identity, and the mapping is returned so the verifier can check the result
against it. The model never has to reconcile two numbering schemes, because it
is only ever shown one.
"""
from __future__ import annotations

from engine import reason

from .base import text_of

_PROMPT = """Write one combined answer to the main question, using only the
findings below.

Rules:
- Keep every citation number exactly as written. They refer to specific sources.
- Every factual sentence must carry at least one citation.
- Never introduce a citation number that does not appear below.
- Where the findings disagree or leave a gap, say so plainly.
- If the findings do not answer the main question, say that instead of padding.
- No preamble, no restating these instructions.

MAIN QUESTION
{question}

FINDINGS
{findings}

COMBINED ANSWER"""


def renumber(sub_results: list) -> tuple[str, dict, list]:
    """Flatten sub-answers into one globally-numbered findings block.

    Returns (findings_text, {global_n: Citation}, ordered_citations).

    Deterministic, and the reason it exists: each sub-answer numbered from 1
    independently, so `[1]` is ambiguous across them. Renumbering by chunk_uid
    also collapses the same passage cited by two sub-answers into ONE global
    number, instead of presenting one source as if it were two.
    """
    mapping: dict[int, object] = {}
    by_uid: dict[str, int] = {}
    ordered: list = []
    blocks: list[str] = []

    for question, ans in sub_results:
        if ans is None or ans.refused or not ans.used:
            continue
        local_to_global: dict[int, int] = {}
        for c in ans.used:
            if c.chunk_uid in by_uid:
                local_to_global[c.n] = by_uid[c.chunk_uid]
                continue
            g = len(ordered) + 1
            by_uid[c.chunk_uid] = g
            mapping[g] = c
            ordered.append(c)
            local_to_global[c.n] = g

        # Rewrite the sub-answer's own citation numbers into global ones.
        text = ans.text
        for local in sorted(local_to_global, reverse=True):
            text = text.replace(f"[{local}]", f"[[G{local_to_global[local]}]]")
        text = text.replace("[[G", "[").replace("]]", "]")
        blocks.append(f"On: {question}\n{text}")

    return "\n\n".join(blocks), mapping, ordered


def build_prompt(question: str, findings: str) -> str:
    return _PROMPT.format(question=question, findings=findings)


def combine(question: str, findings: str) -> str:
    """Ask the reasoner for the combined answer."""
    return text_of(reason(build_prompt(question, findings)))
