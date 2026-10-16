"""Retrieval-augmented answering over the accumulated corpus.

This is the half that was missing after Sprint 4. Search could find relevant
chunks; nothing fed them back into an answer. The engine still reasoned only
over the articles fetched during the current run, so everything the system had
ever read was inert.

Three rules this module holds to, each enforced in code rather than asked for in
a prompt:

  1. The model answers ONLY from the supplied context. It is told so, and the
     context is the only material in the prompt.
  2. Citations are VALIDATED against the retrieved chunks. A model can emit
     `[7]` when six sources were supplied; that citation is fabricated, and a
     fabricated citation inside a system whose whole claim is traceability is
     worse than no citation at all. Invalid ones are detected and reported, not
     quietly rendered.
  3. Refusal is a legitimate answer. If the corpus does not support a claim, the
     honest output says so. A confident answer built from nothing is the failure
     mode this project exists to avoid.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# How much retrieved text to put in front of the model. The reasoner runs on a
# CPU-pinned 8B with a finite window; overflowing it means the tail is silently
# dropped, which would remove sources the answer has already been told to cite.
CONTEXT_BUDGET_CHARS = int(6000)

# Matches [1] or [1, 3] or [1][2]. Deliberately narrow: only bracketed integers.
_CITE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")

REFUSAL_MARKER = "NOT_IN_CORPUS"


@dataclass
class Citation:
    n: int
    document_id: int
    chunk_uid: str
    title: str | None
    url: str | None
    source_name: str | None
    authority_tier: int | None

    def as_dict(self) -> dict:
        return {
            "n": self.n, "document_id": self.document_id,
            "chunk_uid": self.chunk_uid, "title": self.title, "url": self.url,
            "source_name": self.source_name, "authority_tier": self.authority_tier,
        }


@dataclass
class Context:
    text: str
    citations: list[Citation] = field(default_factory=list)
    included: int = 0
    dropped_for_budget: int = 0

    @property
    def is_empty(self) -> bool:
        return not self.citations


def build_context(hits, budget: int = CONTEXT_BUDGET_CHARS) -> Context:
    """Turn ranked chunks into a numbered context block plus a citation map.

    One citation number per CHUNK, not per document: two chunks from the same
    document are separate evidence and are numbered separately, so a reader can
    see which passage supported the claim rather than only which page.
    """
    blocks, citations = [], []
    used = 0
    dropped = 0
    for i, h in enumerate(hits, 1):
        text = (getattr(h, "text", "") or "").strip()
        if not text:
            continue
        n = len(citations) + 1
        header = f"[{n}] {getattr(h, 'title', None) or 'untitled'}"
        src = getattr(h, "source_name", None)
        if src:
            header += f" — {src}"
        block = f"{header}\n{text}"
        if used + len(block) > budget and citations:
            # Stop cleanly at the budget rather than letting the window truncate
            # mid-chunk: a half-chunk is a source the answer may cite for a fact
            # that is no longer in the prompt.
            dropped = len(hits) - (i - 1)
            break
        blocks.append(block)
        used += len(block)
        citations.append(Citation(
            n=n,
            document_id=getattr(h, "document_id", 0),
            chunk_uid=getattr(h, "chunk_uid", ""),
            title=getattr(h, "title", None),
            url=getattr(h, "url", None),
            source_name=getattr(h, "source_name", None),
            authority_tier=getattr(h, "authority_tier", None),
        ))
    return Context(text="\n\n".join(blocks), citations=citations,
                   included=len(citations), dropped_for_budget=max(0, dropped))


def build_prompt(question: str, ctx: Context) -> str:
    """The instruction. Restrictive on purpose.

    Note what is NOT here: no persona, no 'you are an expert analyst'. The task
    is to report what the supplied passages say, and inviting the model to
    inhabit an expert role invites it to supply expertise the passages do not
    contain.

    WHAT CHANGED, AND WHAT DELIBERATELY DID NOT

    The original refusal rule was one line — "if the passages do not contain
    enough to answer, reply NOT_IN_CORPUS" — and it was read far too broadly.
    Measured, reproducibly:

      * "What has happened to the UGC equity regulations?"  -> 3 citations
      * "hey so whats going on with the ugc equity rules"   -> REFUSED

    Same question, same six passages retrieved both times. The model was
    declining on the *wording*, not on missing facts. Separately, three of the
    four failures on the frozen evaluation set were cases where the supporting
    passage ranked #1 or #2 and the model refused anyway.

    Two causes, both addressed here:

      1. Nothing told the model that an informally worded question is still a
         real question.
      2. The rule was ALL-OR-NOTHING. A two-part question with one part
         supported had no option but to refuse everything, so partial support
         produced zero output instead of the half that was citable.

    EVERY ANTI-FABRICATION GUARD IS UNCHANGED, and that is the point. Cite
    every claim, use only real passage numbers, add no outside knowledge. What
    moved is *when* refusing is correct — narrowed from "not enough to answer"
    to "nothing bearing on the question" — not whether citations are policed.
    Loosening a refusal rule is the change most likely to convert a safe miss
    into a fabrication, so this is gated on the frozen set: a run that
    introduces a single fabrication is reverted regardless of what else it
    improves.
    """
    return f"""Answer the question using ONLY the numbered passages below.

Rules:
- Cite every claim with the passage number it came from, like [1] or [2].
- Use ONLY numbers that appear below. Never invent a citation number.
- Do not add background knowledge of your own. If it is not in a passage, it
  does not belong in the answer.
- The question may be loosely or casually worded. Work out what is being asked
  and answer that. Informal phrasing is not a reason to decline.
- Answer as much as the passages DO support. If one part of the question is
  covered and another is not, give the covered part with its citations and add
  one short sentence saying what the passages do not cover. A partial, cited
  answer is more useful than no answer.
- Reply with exactly {REFUSAL_MARKER} on the first line, then one sentence
  naming what is missing, ONLY when the passages contain nothing at all that
  bears on the question. Not because the question is vaguely worded, not
  because its wording differs from the passages, and not because you feel
  unsure — only because the facts are genuinely absent.
- Be concise and factual. No preamble, no summary of these instructions.

PASSAGES
{ctx.text}

QUESTION
{question}

ANSWER"""


def cited_numbers(answer: str) -> set[int]:
    """Every citation number the answer actually used."""
    out: set[int] = set()
    for m in _CITE.finditer(answer or ""):
        for part in m.group(1).split(","):
            part = part.strip()
            if part.isdigit():
                out.add(int(part))
    return out


@dataclass
class Answer:
    text: str
    refused: bool
    used: list[Citation]
    invalid_citations: list[int]
    context: Context

    def as_dict(self) -> dict:
        return {
            "answer": self.text,
            "refused": self.refused,
            "citations": [c.as_dict() for c in self.used],
            # Surfaced, never hidden. A fabricated citation is the one failure
            # this design must not absorb silently.
            "invalid_citations": self.invalid_citations,
            "context_chunks": self.context.included,
            "dropped_for_budget": self.context.dropped_for_budget,
        }


def validate(answer_text: str, ctx: Context) -> Answer:
    """Check the answer against the context it was given.

    Deterministic. No model is asked whether the model was honest.
    """
    text = (answer_text or "").strip()
    refused = text.upper().startswith(REFUSAL_MARKER)

    numbers = cited_numbers(text)
    valid_range = {c.n for c in ctx.citations}
    invalid = sorted(n for n in numbers if n not in valid_range)
    used = [c for c in ctx.citations if c.n in numbers]

    return Answer(text=text, refused=refused, used=used,
                  invalid_citations=invalid, context=ctx)
