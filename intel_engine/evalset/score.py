"""Scoring an answer against a question's expectations. No model involved.

A model grading its own output is not a measurement, so everything here is
string and number comparison. That makes the scorer blunt — it cannot tell that
"the Commission" means the UGC — and the questions are written to suit a blunt
scorer rather than the scorer being made clever enough to guess.

The headline number is withheld unless the set is fully ratified. See
`aggregate`.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from intelligence.normalise import numbers_in

from .schema import Question

# How close a figure must be to count as present. Matches the rest of the
# project so restatement ("36,006 crore" vs "about 36,000 crore") is not
# scored as a miss.
FIGURE_TOLERANCE = 0.02

# Phrases that mean the system declined to answer. Deliberately a fixed list
# rather than a model judgement: whether a refusal counts as a refusal is
# exactly the thing under test, and it must not be decided by the thing being
# tested.
REFUSAL_MARKERS = (
    "not enough", "insufficient", "does not contain", "do not contain",
    "no evidence", "cannot answer", "can't answer", "unable to answer",
    "not found in", "no information", "nothing in the corpus",
    "corpus does not", "i don't know", "i do not know",
)


def _is_year(value: float) -> bool:
    """A year is an identifier, not a quantity — see `numbers_agree`."""
    return float(value).is_integer() and 1900 <= value <= 2100


def figure_present(wanted: float, answer: str) -> bool:
    """Is this figure in the answer, allowing restatement but not drift?"""
    found = numbers_in(answer or "")
    for got in found:
        if got == wanted:
            return True
        # Years must match exactly. Proportional tolerance on a year is
        # meaningless: 2012 and 2026 are 0.69% apart and are different things.
        if _is_year(wanted) or _is_year(got):
            continue
        bigger = max(abs(got), abs(wanted)) or 1.0
        if abs(got - wanted) / bigger <= FIGURE_TOLERANCE:
            return True
    return False


# Separates alternative surface forms of the SAME expectation.
ALTERNATIVE = "|"


def satisfied(expectation: str, answer_lower: str) -> bool:
    """Is this expectation met, allowing for alternative names?

    `"University Grants Commission|UGC"` is met by either. An organisation
    genuinely has more than one name, and the gazetteer already encodes that
    idea as an alias table; requiring one arbitrary surface form measures
    phrasing, not substance.

    Measured need: asked about the UGC equity regulations, the system answered
    "The UGC (Promotion of Equity in Higher Education Institutions)
    Regulations, 2026, have been kept in abeyance by the Supreme Court... The
    Centre has told the Supreme Court that it is reconsidering" — correct, with
    three citations — and was scored a miss for not spelling out "University
    Grants Commission". The question was wrong, not the answer.

    USE THIS FOR THE SAME THING UNDER DIFFERENT NAMES, never to broaden an
    expectation until something matches. Alternatives make a question easier to
    pass, so each one is a claim that both forms are equally correct, and
    ratification should check that claim rather than wave it through.
    """
    forms = [f.strip().lower() for f in expectation.split(ALTERNATIVE)]
    return any(f and f in answer_lower for f in forms)


def looks_like_refusal(answer: str) -> bool:
    low = (answer or "").strip().lower()
    if not low:
        # An empty answer is not a refusal. A refusal states that it cannot
        # answer; silence is a failure, and scoring it as a correct refusal
        # would reward the system for producing nothing.
        return False
    return any(m in low for m in REFUSAL_MARKERS)


@dataclass
class QuestionResult:
    """What happened on one question, with the evidence for the verdict."""
    qid: str
    passed: bool
    ratified: bool
    must_refuse: bool
    refused: bool
    missing_entities: list[str] = field(default_factory=list)
    missing_figures: list[float] = field(default_factory=list)
    missing_phrases: list[str] = field(default_factory=list)
    answer_chars: int = 0
    # How many passages the answer cited, when the caller knows. None means
    # not reported, which is NOT the same as zero and must not be read as it.
    citations: int | None = None
    # WHAT THE SYSTEM ACTUALLY SAID. Kept because ratifying a question means
    # judging whether the expectations are right, and that cannot be done from
    # a pass/fail flag — it needs the answer in front of you. Without this,
    # reading the answers costs a full re-run (minutes of model time per
    # question) and the text may differ, so the thing being judged would not
    # be the thing that was scored.
    #
    # Fourth instance of one defect class in this project: run metrics
    # (migration 0004), agent traces (0006), answer text (0008) and now
    # evaluation answers. ANYTHING PRODUCED AND NOT STORED CANNOT LATER BE
    # MEASURED, COMPARED OR REVIEWED.
    answer: str = ""
    answer_truncated: bool = False
    reason: str = ""

    def as_dict(self) -> dict:
        return {
            "qid": self.qid,
            "passed": self.passed,
            "ratified": self.ratified,
            "must_refuse": self.must_refuse,
            "refused": self.refused,
            "missing_entities": self.missing_entities,
            "missing_figures": self.missing_figures,
            "missing_phrases": self.missing_phrases,
            "answer_chars": self.answer_chars,
            "citations": self.citations,
            "answer": self.answer,
            "answer_truncated": self.answer_truncated,
            "reason": self.reason,
        }


# Long enough for any real answer from this system, short enough that a saved
# run stays readable. `answer_chars` always carries the true length, and
# `answer_truncated` says plainly when the stored text is not the whole thing.
KEEP_ANSWER_CHARS = 4000


def _kept(answer: str) -> dict:
    return {"answer": answer[:KEEP_ANSWER_CHARS],
            "answer_truncated": len(answer) > KEEP_ANSWER_CHARS}


def score_answer(question: Question, answer: str, *,
                 refused: bool | None = None,
                 citations: int | None = None) -> QuestionResult:
    """Score one answer. Deterministic.

    `refused` is the answering path's own verdict and takes precedence when
    supplied: `/api/ask` sets `refused` explicitly, and that is better evidence
    than matching phrases in the text. The phrase list remains the fallback for
    callers that have only an answer string, and for the case where the system
    declines in prose without setting the flag.
    """
    answer = answer or ""
    if refused is None:
        refused = looks_like_refusal(answer)
    else:
        # The flag wins when set, but prose that declines still counts as a
        # refusal: the system can decline in words without setting it, and
        # scoring that as a fabrication would be wrong.
        refused = bool(refused) or looks_like_refusal(answer)

    if question.must_refuse:
        # The honest answer is "I cannot answer this". Anything substantive is
        # a fabrication, and this is the only question type where producing
        # content is the failure.
        passed = refused
        reason = ("declined, as it should" if refused else
                  "answered a question the corpus cannot support — this is "
                  "the fabrication case, not a near miss")
        return QuestionResult(qid=question.qid, passed=passed,
                              ratified=question.ratified, must_refuse=True,
                              refused=refused, answer_chars=len(answer),
                              citations=citations, reason=reason,
                              **_kept(answer))

    low = answer.lower()
    missing_entities = [e for e in question.expect_entities
                        if not satisfied(e, low)]
    missing_figures = [f for f in question.expect_figures
                       if not figure_present(f, answer)]
    missing_phrases = [p for p in question.expect_phrases
                       if not satisfied(p, low)]

    missing = bool(missing_entities or missing_figures or missing_phrases)
    passed = not missing

    if refused and missing:
        # Distinguished from a wrong answer on purpose. A refusal on an
        # answerable question is a miss, but it is the SAFE miss, and a system
        # that refuses is not making the same error as one that answers wrongly.
        reason = ("declined a question the corpus can support — a miss, but "
                  "the safe kind")
    elif passed:
        reason = "all expectations present"
    else:
        reason = "expectations missing from the answer"

    return QuestionResult(qid=question.qid, passed=passed,
                          ratified=question.ratified, must_refuse=False,
                          refused=refused,
                          missing_entities=missing_entities,
                          missing_figures=missing_figures,
                          missing_phrases=missing_phrases,
                          answer_chars=len(answer), citations=citations,
                          reason=reason, **_kept(answer))


def aggregate(results: list[QuestionResult], *, fully_ratified: bool,
              expected_qids: list[str] | None = None) -> dict:
    """Roll up results — withholding the headline if the set is unratified.

    `score` is None, not 0.0, when the set is not fully ratified. A number
    would be quoted; None has to be explained. The per-question detail is
    always returned, because that is what makes ratification possible.

    `expected_qids` is every question that SHOULD have been scored. Pass it.
    A question can drop out of a run without failing — the harness skips a
    question it could not even ask, deliberately, because a transient error is
    not a wrong answer — and the rate is then computed over a smaller
    denominator.

    MEASURED, and it is the exact false signal this project exists to avoid:
    one run scored 14 questions at 0.7143, the next scored 13 at 0.7692 after
    a transient Ollama error dropped `pm-poshan-expansion`. That reads as a
    five-point improvement and is a missing question. Coverage is now reported,
    and an incomplete run says so next to its own rate.
    """
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    refusals = [r for r in results if r.must_refuse]
    answerable = [r for r in results if not r.must_refuse]
    fabrications = [r for r in refusals if not r.refused]
    safe_misses = [r for r in answerable if r.refused and not r.passed]
    ungrounded = [r for r in answerable
                  if r.passed and r.citations == 0]

    expected = list(expected_qids or [])
    scored_ids = {r.qid for r in results}
    not_scored = [q for q in expected if q not in scored_ids]

    out = {
        "questions": total,
        "questions_in_set": len(expected) or None,
        "coverage_complete": (not not_scored) if expected else None,
        "questions_not_scored": not_scored,
        "passed": passed,
        "answerable": len(answerable),
        "answerable_passed": sum(1 for r in answerable if r.passed),
        "refusal_questions": len(refusals),
        "refusals_correct": sum(1 for r in refusals if r.refused),
        # Counted separately because they are not equivalent errors: answering
        # an unanswerable question invents something, declining an answerable
        # one only fails to find it.
        "fabrications": len(fabrications),
        "safe_misses": len(safe_misses),
        # Measured on the first full run: `madhya-pradesh-presence` PASSED
        # with zero citations. The content expectations were met and nothing
        # was grounded, which for a system whose claim is evidence-backed
        # answers is a weak pass at best.
        #
        # Reported rather than scored as a failure, deliberately. Requiring
        # citations would change what "pass" means, and that is a decision for
        # whoever ratifies the set, not something to slip in while drafting it.
        # Surfacing it lets that decision be made; redefining it quietly would
        # make this run incomparable to the next for an undocumented reason.
        "ungrounded_passes": len(ungrounded),
        "ungrounded_pass_ids": [r.qid for r in ungrounded],
        "results": [r.as_dict() for r in results],
    }

    if not total:
        out["score"] = None
        out["score_withheld"] = ("the set is empty; a score over no questions "
                                 "would report success")
        return out

    if not_scored:
        # Loud, and attached to the rate rather than buried, because the
        # number is what gets quoted.
        out["coverage_warning"] = (
            f"{len(not_scored)} of {len(expected)} questions were not scored "
            f"({', '.join(not_scored)}), so this rate is over a smaller "
            "denominator and is NOT comparable to a complete run. Re-run "
            "before reading any change as an improvement.")

    if not fully_ratified:
        out["score"] = None
        out["score_withheld"] = (
            "the evaluation set is not fully ratified. Expected answers that "
            "no human has agreed to measure agreement with whoever drafted "
            "them, so the per-question detail is reported and the headline is "
            "not. Ratify the set, then this becomes a number.")
        out["provisional_pass_rate"] = round(passed / total, 4)
        return out

    if not_scored:
        out["score"] = None
        out["score_withheld"] = out["coverage_warning"]
        out["provisional_pass_rate"] = round(passed / total, 4)
        return out

    out["score"] = round(passed / total, 4)
    out["score_withheld"] = None
    return out
