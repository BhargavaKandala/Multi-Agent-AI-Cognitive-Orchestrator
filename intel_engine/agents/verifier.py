"""Verifier — check the agents' output against their own evidence.

**Calls no model.** This is the deliberate centre of the whole design: the thing
that decides whether an answer is adequately sourced must not itself be a
guess. Asking a model "was that well-cited?" produces another plausible
paragraph, not a measurement.

Everything here is countable:

  * does every citation number resolve to a passage that was actually supplied?
  * how many sentences assert something with no citation at all?
  * did any sub-question come back with no evidence, or with a refusal?
  * does the final synthesis cite only sources that its inputs cited?

The verdict is a report, not a gate. It does not rewrite or suppress the answer
— it states what is weak about it, and the caller decides. Suppressing a
poorly-sourced answer would hide the system's own limits, which is the opposite
of what this project is for.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import retrieval

# A sentence, roughly: ends at . ! ? followed by space or end. Good enough to
# count unsupported assertions, and deliberately not a parser.
_SENT = re.compile(r"[^.!?]+[.!?]?")

# Phrases that are not factual assertions and so need no citation.
_NON_ASSERTION = (
    "not_in_corpus", "the passages do not", "the passages don't",
    "no passage", "insufficient", "cannot be answered", "not covered",
)


@dataclass
class Verdict:
    sub_answers: int = 0
    refused: int = 0
    no_evidence: int = 0
    total_citations: int = 0
    invalid_citations: list[int] = field(default_factory=list)
    uncited_sentences: list[str] = field(default_factory=list)
    unknown_sources_in_synthesis: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    has_answer: bool = False

    @property
    def answered(self) -> bool:
        """Did the run actually produce something, rather than nothing?

        Separated from `grounded` because the first real run exposed the
        confusion: three refusals and zero citations reported `grounded: True`,
        since an empty answer trivially contains no bad citations. "Nothing was
        said" and "everything said was sourced" are different facts and must
        not share one flag.
        """
        return self.has_answer and self.sub_answers > self.refused

    @property
    def grounded(self) -> bool:
        """Is every assertion backed by a citation that resolves?

        Requires that there IS an answer — otherwise this reports success for a
        run that produced nothing at all.

        Note what this does NOT claim: that the answer is TRUE. It claims the
        answer points at real passages for everything it asserts. Truth would
        need the passages themselves to be checked, which is a different and
        much harder problem.
        """
        return (self.answered
                and not self.invalid_citations
                and not self.uncited_sentences
                and not self.unknown_sources_in_synthesis)

    @property
    def outcome(self) -> str:
        """One word for what happened, so a reader never has to infer it."""
        if not self.answered:
            if self.no_evidence and not self.sub_answers:
                return "no_evidence_in_corpus"
            if self.refused:
                return "evidence_insufficient"
            return "no_answer"
        return "grounded" if self.grounded else "answer_not_fully_sourced"

    def as_dict(self) -> dict:
        return {
            "outcome": self.outcome,
            "answered": self.answered,
            "grounded": self.grounded,
            "sub_answers": self.sub_answers,
            "refused": self.refused,
            "no_evidence": self.no_evidence,
            "total_citations": self.total_citations,
            "invalid_citations": self.invalid_citations,
            "uncited_sentences": self.uncited_sentences,
            "unknown_sources_in_synthesis": self.unknown_sources_in_synthesis,
            "warnings": self.warnings,
            "claim": ("`grounded` means every assertion resolves to a supplied "
                      "passage AND an answer exists. It is a statement about "
                      "sourcing, NOT about truth."),
        }


def uncited_assertions(text: str) -> list[str]:
    """Sentences that assert something and cite nothing."""
    out = []
    for raw in _SENT.findall(text or ""):
        s = raw.strip()
        if len(s) < 25:                      # fragments, headings, list labels
            continue
        low = s.lower()
        if any(p in low for p in _NON_ASSERTION):
            continue
        if not retrieval.cited_numbers(s):
            out.append(s[:160])
    return out


def verify(sub_results: list, synthesis: str | None,
           synthesis_sources: set[int] | None = None) -> Verdict:
    """Check a whole multi-agent run.

    `sub_results` is a list of (question, Answer|None) pairs. `synthesis` is the
    final combined text, and `synthesis_sources` the citation numbers it was
    legitimately allowed to use.
    """
    v = Verdict(has_answer=bool((synthesis or "").strip()))
    for _q, ans in sub_results:
        if ans is None:
            v.no_evidence += 1
            continue
        v.sub_answers += 1
        if ans.refused:
            v.refused += 1
        v.total_citations += len(ans.used)
        for n in ans.invalid_citations:
            if n not in v.invalid_citations:
                v.invalid_citations.append(n)

    if v.no_evidence:
        v.warnings.append(
            f"{v.no_evidence} sub-question(s) found no evidence in the corpus — "
            "the archive does not cover them, which is a gap in the data rather "
            "than a failure of reasoning")
    if v.refused:
        v.warnings.append(
            f"{v.refused} sub-question(s) had evidence but it was judged "
            "insufficient to answer")
    if v.invalid_citations:
        v.warnings.append(
            f"fabricated citation number(s) {v.invalid_citations} — the model "
            "cited passages that were never supplied")

    if synthesis:
        v.uncited_sentences = uncited_assertions(synthesis)
        if v.uncited_sentences:
            v.warnings.append(
                f"{len(v.uncited_sentences)} sentence(s) in the final answer "
                "assert something without citing a source")
        if synthesis_sources is not None:
            used = retrieval.cited_numbers(synthesis)
            unknown = sorted(n for n in used if n not in synthesis_sources)
            v.unknown_sources_in_synthesis = unknown
            if unknown:
                v.warnings.append(
                    f"the final answer cites {unknown}, which no sub-answer "
                    "provided — the synthesis invented provenance")
    return v
