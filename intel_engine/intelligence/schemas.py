"""Validated contracts for extracted knowledge.

THE RULE: a model may PROPOSE structure; only validated structure is PERSISTED.

Everything a model emits passes through these Pydantic models before it can
reach the database. That is not ceremony. Extraction is the one place where a
language model's output becomes durable fact, and anything that survives here
will later be counted, corroborated, cited and possibly trained on. Storing raw
model JSON would mean storing whatever the model happened to produce that day,
including malformed types, invented enum values and empty strings — and no
amount of downstream care recovers from that.

Rejection is the normal case, not an error path. A model that returns nine good
findings and one malformed one should contribute nine.
"""

from __future__ import annotations

import re
from datetime import date
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

# --- closed vocabularies ---------------------------------------------------
# Closed on purpose. An open string field would let the model coin a new finding
# type on every run, and a category system with 400 categories is no category
# system at all.

FindingType = Literal[
    "policy_change", "statistic", "institutional_action", "programme",
    "funding", "regulation", "research_finding", "event", "infrastructure",
    "demographic_trend",
]

EntityType = Literal[
    "person", "institution", "government_body", "organisation", "programme",
    "policy", "location", "scheme", "other",
]

Predicate = Literal[
    "funds", "regulates", "operates", "announces", "affects", "partners_with",
    "located_in", "part_of", "implements", "reports_on",
]

FINDING_TYPES = list(FindingType.__args__)
ENTITY_TYPES = list(EntityType.__args__)
PREDICATES = list(Predicate.__args__)

# A statement must be a claim, not a fragment. These bounds are deliberate: too
# short and it carries no content ("funding increased"); too long and the model
# has pasted a paragraph instead of isolating a claim.
MIN_STATEMENT = 25
MAX_STATEMENT = 400


class ExtractedEntity(BaseModel):
    """One actor named in a finding, as the model saw it."""
    name: str = Field(description="The entity's name exactly as written in the source.")
    entity_type: EntityType
    role: Optional[str] = Field(
        default=None, description="actor, target, or mentioned.")

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        v = re.sub(r"\s+", " ", (v or "")).strip(" .,;:\"'")
        if len(v) < 2:
            raise ValueError("entity name too short")
        if len(v) > 160:
            raise ValueError("entity name implausibly long")
        return v


class ExtractedLocation(BaseModel):
    """Where a finding applies. All parts optional — most sources name only one."""
    country: Optional[str] = None
    state: Optional[str] = None
    district: Optional[str] = None
    city: Optional[str] = None

    @model_validator(mode="after")
    def _not_empty(self):
        if not any([self.country, self.state, self.district, self.city]):
            raise ValueError("location has no administrative level set")
        return self


class ExtractedRelationship(BaseModel):
    """A typed edge the model claims the text supports."""
    subject: str
    predicate: Predicate
    object: str

    @model_validator(mode="after")
    def _distinct(self):
        if self.subject.strip().lower() == self.object.strip().lower():
            # "X regulates X" is never informative and is a common model artefact.
            raise ValueError("self-referential relationship")
        return self


class ExtractedFinding(BaseModel):
    """One structured claim drawn from one document."""
    finding_type: FindingType
    statement: str = Field(
        description="A single self-contained factual claim from the source.")
    entities: List[ExtractedEntity] = Field(default_factory=list)
    locations: List[ExtractedLocation] = Field(default_factory=list)
    event_date: Optional[date] = None
    confidence: float = Field(
        default=0.5, ge=0.0, le=1.0,
        description="How clearly the source states this, 0-1.")

    @field_validator("statement")
    @classmethod
    def _check_statement(cls, v: str) -> str:
        v = re.sub(r"\s+", " ", (v or "")).strip()
        if len(v) < MIN_STATEMENT:
            raise ValueError(f"statement under {MIN_STATEMENT} chars")
        if len(v) > MAX_STATEMENT:
            raise ValueError(f"statement over {MAX_STATEMENT} chars")
        # Models sometimes narrate the task instead of extracting from the text.
        # Such a "finding" would be a claim about the model, stored as if it were
        # a claim about the world.
        low = v.lower()
        for tell in ("the document", "this article", "the text states",
                     "the source says", "as an ai", "i cannot", "no information"):
            if low.startswith(tell):
                raise ValueError(f"meta-commentary, not a claim: {tell!r}")
        return v


class ExtractionResult(BaseModel):
    """Everything the model proposes from a single document."""
    findings: List[ExtractedFinding] = Field(default_factory=list)
    relationships: List[ExtractedRelationship] = Field(default_factory=list)


class ValidationReport(BaseModel):
    """What survived validation, and what did not.

    Counting rejections is as important as counting acceptances: a run where the
    model proposed 30 findings and 28 were discarded is a broken extraction
    prompt, and that fact should be visible rather than inferred from a low
    finding count.
    """
    proposed_findings: int = 0
    accepted_findings: int = 0
    proposed_relationships: int = 0
    accepted_relationships: int = 0
    rejections: List[str] = Field(default_factory=list)

    def reject(self, what: str, why: str) -> None:
        # Bounded: a pathological run must not turn the report into the payload.
        if len(self.rejections) < 40:
            self.rejections.append(f"{what}: {why}")

    @property
    def acceptance_rate(self) -> float:
        if not self.proposed_findings:
            return 0.0
        return self.accepted_findings / self.proposed_findings
