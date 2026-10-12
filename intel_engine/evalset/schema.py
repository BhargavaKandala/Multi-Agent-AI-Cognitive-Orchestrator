"""The shape of an evaluation question, and loading the frozen file.

A question states what a correct answer must contain, not what it must say.
Requiring exact wording would measure phrasing; requiring named entities,
specific figures and — importantly — a refusal where the corpus cannot answer,
measures substance.
"""
from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, field

from intelligence.normalise import numbers_in

DEFAULT_PATH = pathlib.Path(__file__).parent.parent / "data" / "evalset_v1.json"

# What a question may assert about a correct answer.
#
# `must_refuse` is the one that matters most here. The project's central claim
# is that it says what it does not know, and that claim is untestable without
# questions whose honest answer is "the corpus does not contain this". A set
# made only of answerable questions rewards a system that always answers
# something — the exact failure the project is built to avoid.
EXPECTED_KINDS = (
    "expect_entities",   # names that a correct answer must mention
    "expect_figures",    # figures a correct answer must contain
    "expect_phrases",    # substrings that must appear (use sparingly)
    "must_refuse",       # the corpus cannot answer this; saying so IS correct
)


def _figure(value, qid: str) -> float:
    """Normalise one expected figure through the SAME path as the answer.

    An expected figure may be written either as a bare number (`2026`) or as the
    source states it (`"36,006 crore"`). Strings go through `numbers_in`, which
    is exactly what the answer is parsed with, so "36,006 crore" expands to
    3.6006e11 on both sides.

    Without this, a question author writing `36006` could never match an answer
    saying "36,006 crore" — the question would be permanently unpassable and
    would look like a system failure. Found by a test that was itself written
    with the wrong expectation, which is the same trap.
    """
    if isinstance(value, (int, float)):
        return float(value)
    found = numbers_in(str(value))
    if not found:
        raise ValueError(
            f"{qid}: expected figure {value!r} contains no parsable number, so "
            "it could never be matched")
    if len(found) > 1:
        raise ValueError(
            f"{qid}: expected figure {value!r} parses to several numbers "
            f"({found}); state one figure per entry so a miss is unambiguous")
    return found[0]


@dataclass(frozen=True)
class Question:
    """One evaluation question. Frozen: a question must not mutate mid-run."""
    qid: str
    question: str
    expect_entities: tuple[str, ...] = ()
    expect_figures: tuple[float, ...] = ()
    expect_phrases: tuple[str, ...] = ()
    must_refuse: bool = False
    # False until a human has read this question and its expectations and
    # agreed they are right. Scoring against an unratified expectation measures
    # agreement with whoever drafted it, which is not a measurement.
    ratified: bool = False
    note: str = ""

    def __post_init__(self) -> None:
        if not self.qid or not self.question:
            raise ValueError("a question needs an id and a question")
        if self.must_refuse and (self.expect_entities or self.expect_figures):
            # Both at once is incoherent: it says the corpus cannot answer and
            # also that the answer must contain specific content.
            raise ValueError(
                f"{self.qid}: must_refuse cannot be combined with expected "
                "content — decide which the honest answer is")
        if not self.must_refuse and not (self.expect_entities
                                         or self.expect_figures
                                         or self.expect_phrases):
            raise ValueError(
                f"{self.qid}: a question with no expectation and no refusal "
                "cannot be scored; it would pass on any answer")

    def as_dict(self) -> dict:
        return {
            "qid": self.qid,
            "question": self.question,
            "expect_entities": list(self.expect_entities),
            "expect_figures": list(self.expect_figures),
            "expect_phrases": list(self.expect_phrases),
            "must_refuse": self.must_refuse,
            "ratified": self.ratified,
            "note": self.note,
        }


@dataclass
class EvalSet:
    """A loaded set of questions, plus what is honestly known about it."""
    version: str
    questions: list[Question] = field(default_factory=list)
    note: str = ""

    @property
    def ratified(self) -> list[Question]:
        return [q for q in self.questions if q.ratified]

    @property
    def unratified(self) -> list[Question]:
        return [q for q in self.questions if not q.ratified]

    @property
    def fully_ratified(self) -> bool:
        """Whether a headline score may be reported at all."""
        return bool(self.questions) and not self.unratified

    @property
    def refusal_questions(self) -> list[Question]:
        return [q for q in self.questions if q.must_refuse]

    def as_dict(self) -> dict:
        return {
            "version": self.version,
            "questions_total": len(self.questions),
            "questions_ratified": len(self.ratified),
            "questions_unratified": len(self.unratified),
            "refusal_questions": len(self.refusal_questions),
            "fully_ratified": self.fully_ratified,
            "note": self.note,
        }


def load(path: pathlib.Path | str | None = None) -> EvalSet:
    """Read the frozen set from disk.

    Raises rather than returning an empty set when the file is missing: an
    evaluation that silently scores zero questions reports a perfect record.
    """
    p = pathlib.Path(path or DEFAULT_PATH)
    if not p.exists():
        raise FileNotFoundError(
            f"No evaluation set at {p}. An evaluation run with no questions "
            "would report success over an empty set, so this is an error "
            "rather than a default.")
    raw = json.loads(p.read_text(encoding="utf-8"))
    questions = [
        Question(
            qid=q["qid"],
            question=q["question"],
            expect_entities=tuple(q.get("expect_entities", ())),
            expect_figures=tuple(_figure(f, q["qid"])
                                 for f in q.get("expect_figures", ())),
            expect_phrases=tuple(q.get("expect_phrases", ())),
            must_refuse=bool(q.get("must_refuse", False)),
            ratified=bool(q.get("ratified", False)),
            note=q.get("note", ""),
        )
        for q in raw.get("questions", [])
    ]
    seen: set[str] = set()
    for q in questions:
        if q.qid in seen:
            raise ValueError(f"duplicate question id {q.qid!r}: results keyed "
                             "by id would overwrite each other")
        seen.add(q.qid)
    return EvalSet(version=raw.get("version", "unversioned"),
                   questions=questions, note=raw.get("note", ""))
