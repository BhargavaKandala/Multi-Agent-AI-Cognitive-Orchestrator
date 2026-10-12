"""The declared quality floor.

Every threshold is a constant in this file with the reason beside it, so the
floor is auditable rather than scattered through the exporter. The Sprint 9
Definition of Done asks for "a declared quality floor, and an honest count of
how many examples actually cleared it" — a floor you have to reverse-engineer
from code is not declared.

Nothing here calls a model. Whether an example is fit to train on must be a
fixed rule, or the dataset changes shape depending on what a grader felt like
saying that day.
"""
from __future__ import annotations

import os

import domain

# A document shorter than this was fetched but not really read. Eight documents
# in the current corpus sit below it (14, 93, 97 and 100 characters among them),
# each having cost a full reasoning pass. Training on them would teach a model
# to produce confident structure from almost no evidence, which is the exact
# failure this project exists to avoid.
MIN_DOCUMENT_CHARS = 400

# An extraction example needs at least one accepted claim, or there is nothing
# to learn the mapping from.
MIN_FINDINGS_PER_DOCUMENT = 1

# Grounded-answer examples are gated on the Sprint 7 composite. 0.8 is strict:
# it requires every citation to resolve and essentially every assertion to carry
# one. A lower bar would admit answers with uncited sentences, and a model
# trained on those learns that uncited assertions are acceptable.
MIN_COMPOSITE = 0.80

# An answer must also have been judged free of fixable defects. A run can score
# well and still carry a defect that happens to be unfixable (no evidence in the
# corpus); `passed` is the flag that distinguishes the two.
REQUIRE_PASSED = True

# Below this, a train/validation split cannot mean anything. Stated as a
# constant because the alternative — producing a 2/1 split and calling it a
# dataset — is how a worthless benchmark gets taken seriously.
# Whether the export requires a positive topical match. The ingestion gate
# stops NEW off-domain documents; this stops the ones already stored from
# reaching a training set. Both are needed — the archive predates the gate.
REQUIRE_ON_TOPIC = os.getenv("DATASET_REQUIRE_ON_TOPIC", "1") != "0"

MIN_DOCUMENTS_FOR_SPLIT = 20
MIN_EXAMPLES_FOR_SPLIT = 50

REJECTION_REASONS = (
    "document_too_short",
    "no_accepted_findings",
    "composite_below_floor",
    "did_not_pass_verification",
    "duplicate",
    "missing_provenance",
    "empty_output",
    "off_domain",
)


def criteria() -> dict:
    """The floor, as data. Stored with every export so a dataset version can be
    regenerated exactly, and so a change to the floor is visible in the record
    rather than being an unexplained change in the counts."""
    return {
        "min_document_chars": MIN_DOCUMENT_CHARS,
        "min_findings_per_document": MIN_FINDINGS_PER_DOCUMENT,
        "min_composite": MIN_COMPOSITE,
        "require_passed": REQUIRE_PASSED,
        "min_documents_for_split": MIN_DOCUMENTS_FOR_SPLIT,
        "min_examples_for_split": MIN_EXAMPLES_FOR_SPLIT,
        "require_on_topic": REQUIRE_ON_TOPIC,
    }


def document_ok(chars: int | None, findings: int,
                topic_text: str | None = None) -> str | None:
    """None if the document qualifies, else the rejection reason.

    `topic_text` is the title plus the opening of the body. Passing None skips
    the topical check — that is for callers testing the size floors in
    isolation, NOT a default to rely on, and `export.py` always passes it.
    """
    if not chars or chars < MIN_DOCUMENT_CHARS:
        return "document_too_short"
    if findings < MIN_FINDINGS_PER_DOCUMENT:
        return "no_accepted_findings"
    # Length and claim count say a document is SUBSTANTIAL, not that it is
    # RELEVANT. Ingestion stored off-domain material for months (a cryo-EM
    # structure, Jakarta housing policy, Scottish drug deaths), all of it long
    # and claim-rich, so every one of those passed the two floors above and
    # would have been exported as training data for an education-policy model.
    # Teaching a model on off-domain text is worse than teaching it less.
    if REQUIRE_ON_TOPIC and topic_text is not None             and not domain.is_on_topic(topic_text):
        return "off_domain"
    return None


def answer_ok(composite: float | None, passed: bool | None,
              has_citations: bool) -> str | None:
    """None if the answer qualifies, else the rejection reason."""
    if composite is None or composite < MIN_COMPOSITE:
        return "composite_below_floor"
    if REQUIRE_PASSED and not passed:
        return "did_not_pass_verification"
    if not has_citations:
        return "missing_provenance"
    return None
