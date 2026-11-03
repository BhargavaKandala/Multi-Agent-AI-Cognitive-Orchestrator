"""Persistence for extracted knowledge — every reference resolved before insert.

The invariant this module exists to hold: NOTHING IS WRITTEN WITH AN UNRESOLVED
REFERENCE. A finding needs a real document_id. A relationship needs two real
entity_ids and at least one supporting finding. If a reference cannot be
resolved the row is skipped and counted, never inserted with a placeholder.

Entity resolution happens here rather than in the model: identity is decided by
`normalise.name_key`, which is pure and gives the same answer every time.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from storage.db import engine
from storage.models import (contradictions, decisions, entities, entity_aliases,
                            finding_entities, finding_locations, findings,
                            relationship_evidence, relationships)

from .normalise import canonical_form, name_key, statement_key
from .schemas import ExtractionResult


@dataclass
class PersistReport:
    """What actually reached the database."""
    findings_written: int = 0
    entities_created: int = 0
    entities_matched: int = 0
    aliases_written: int = 0
    relationships_written: int = 0
    evidence_written: int = 0
    locations_written: int = 0
    skipped: list[str] = field(default_factory=list)

    def skip(self, why: str) -> None:
        if len(self.skipped) < 30:
            self.skipped.append(why)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


# ---------------------------------------------------------------------------
# Entity resolution
# ---------------------------------------------------------------------------

def resolve_entity(conn, name: str, entity_type: str,
                   report: PersistReport | None = None) -> int | None:
    """Find or create the canonical entity for a surface form.

    Order matters:
      1. an alias already recorded for this spelling — the cheapest and most
         authoritative answer, because it was resolved before;
      2. an entity whose own name key matches;
      3. create it.

    The surface form is always recorded as an alias, so the second occurrence of
    an unusual spelling is a single indexed lookup rather than a re-derivation.
    """
    key = name_key(name)
    if not key:
        if report:
            report.skip(f"entity name normalised to nothing: {name[:40]!r}")
        return None

    existing_alias = conn.execute(
        select(entity_aliases.c.entity_id).where(entity_aliases.c.alias_key == key)
    ).scalar_one_or_none()
    if existing_alias is not None:
        if report:
            report.entities_matched += 1
        return existing_alias

    entity_id = conn.execute(
        select(entities.c.entity_id).where(entities.c.entity_type == entity_type,
                                           entities.c.name_key == key)
    ).scalar_one_or_none()

    if entity_id is None:
        entity_id = conn.execute(
            pg_insert(entities)
            .values(entity_type=entity_type, canonical_name=canonical_form(name),
                    name_key=key)
            # Concurrent runs can race on the same new entity; the unique
            # constraint makes that safe and this makes it silent.
            .on_conflict_do_nothing(index_elements=[entities.c.entity_type,
                                                    entities.c.name_key])
            .returning(entities.c.entity_id)
        ).scalar_one_or_none()
        if entity_id is None:
            entity_id = conn.execute(
                select(entities.c.entity_id).where(
                    entities.c.entity_type == entity_type,
                    entities.c.name_key == key)
            ).scalar_one()
            if report:
                report.entities_matched += 1
        elif report:
            report.entities_created += 1
    elif report:
        report.entities_matched += 1

    written = conn.execute(
        pg_insert(entity_aliases)
        .values(entity_id=entity_id, alias_key=key,
                surface_form=canonical_form(name))
        .on_conflict_do_nothing(index_elements=[entity_aliases.c.alias_key])
        .returning(entity_aliases.c.alias_id)
    ).scalar_one_or_none()
    if written is not None and report:
        report.aliases_written += 1

    return entity_id


def _current_prompt_fingerprint() -> str | None:
    """The extraction prompt in force, or None if it cannot be determined.

    Imported lazily to keep `persist` free of a circular dependency on the
    extractor, and failing to None rather than raising: provenance is valuable
    but it must never be the reason a validated claim is lost.
    """
    try:
        from .extract import prompt_fingerprint
        return prompt_fingerprint()
    except Exception:                                        # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# The write path
# ---------------------------------------------------------------------------

def persist_extraction(result: ExtractionResult, *, document_id: int,
                       run_id: str | None, extraction_model: str,
                       extraction_method: str = "llm_json_schema",
                       prompt_fingerprint: str | None = None
                       ) -> PersistReport:
    """Write validated findings, entities, relationships and locations.

    One transaction. Either the document's knowledge lands or none of it does —
    a half-written finding set with dangling entities would be worse than
    nothing, because it looks like data.
    """
    report = PersistReport()
    if not result.findings:
        return report

    with engine().begin() as conn:
        # Surface form -> entity_id, for this document. Relationship endpoints
        # are matched against it, which is what guarantees an edge is anchored
        # in the same evidence as the findings.
        name_to_entity: dict[str, int] = {}
        # entity_id -> a finding that mentioned it, for relationship provenance.
        entity_to_finding: dict[int, int] = {}

        for f in result.findings:
            finding_id = conn.execute(
                insert(findings).values(
                    document_id=document_id, run_id=run_id,
                    finding_type=f.finding_type, statement=f.statement,
                    statement_key=statement_key(f.statement),
                    event_date=f.event_date, confidence=f.confidence,
                    extraction_method=extraction_method,
                    extraction_model=extraction_model,
                    # Defaults to the prompt currently in force rather than
                    # NULL: a caller that forgets to pass it would otherwise
                    # silently create claims indistinguishable from the 351
                    # that genuinely predate tracking.
                    prompt_fingerprint=(prompt_fingerprint
                                        or _current_prompt_fingerprint()),
                ).returning(findings.c.finding_id)
            ).scalar_one()
            report.findings_written += 1

            for ent in f.entities:
                entity_id = resolve_entity(conn, ent.name, ent.entity_type, report)
                if entity_id is None:
                    continue
                name_to_entity[ent.name.lower()] = entity_id
                entity_to_finding.setdefault(entity_id, finding_id)
                conn.execute(
                    pg_insert(finding_entities)
                    .values(finding_id=finding_id, entity_id=entity_id,
                            role=ent.role)
                    .on_conflict_do_nothing(
                        index_elements=[finding_entities.c.finding_id,
                                        finding_entities.c.entity_id])
                )

            for loc in f.locations:
                parts = [loc.country, loc.state, loc.district, loc.city]
                conn.execute(insert(finding_locations).values(
                    finding_id=finding_id, country=loc.country, state=loc.state,
                    district=loc.district, city=loc.city,
                    name_key=name_key(" ".join(p for p in parts if p)),
                    confidence=f.confidence,
                    # Model-derived, and labelled as such: a statistic can then
                    # exclude inferred geography when rigour matters.
                    extraction_method="model",
                ))
                report.locations_written += 1

        for rel in result.relationships:
            subject_id = name_to_entity.get(rel.subject.lower())
            object_id = name_to_entity.get(rel.object.lower())
            if subject_id is None or object_id is None:
                report.skip(f"relationship endpoint unresolved: "
                            f"{rel.subject[:28]} -{rel.predicate}-> {rel.object[:28]}")
                continue
            if subject_id == object_id:
                report.skip("relationship collapsed to a single entity after "
                            "normalisation")
                continue

            relationship_id = conn.execute(
                pg_insert(relationships)
                .values(subject_entity_id=subject_id, predicate=rel.predicate,
                        object_entity_id=object_id, confidence=None,
                        extraction_method=extraction_method,
                        extraction_model=extraction_model)
                .on_conflict_do_nothing(
                    index_elements=[relationships.c.subject_entity_id,
                                    relationships.c.predicate,
                                    relationships.c.object_entity_id])
                .returning(relationships.c.relationship_id)
            ).scalar_one_or_none()
            if relationship_id is None:
                # The edge already existed. A second observation adds EVIDENCE
                # to it rather than a duplicate row — that is what makes
                # relationship corroboration countable.
                relationship_id = conn.execute(
                    select(relationships.c.relationship_id).where(
                        relationships.c.subject_entity_id == subject_id,
                        relationships.c.predicate == rel.predicate,
                        relationships.c.object_entity_id == object_id)
                ).scalar_one()
            else:
                report.relationships_written += 1

            supporting = entity_to_finding.get(subject_id) or \
                entity_to_finding.get(object_id)
            if supporting is None:
                report.skip("relationship has no supporting finding — not stored")
                continue
            written = conn.execute(
                pg_insert(relationship_evidence)
                .values(relationship_id=relationship_id, finding_id=supporting,
                        document_id=document_id)
                .on_conflict_do_nothing(
                    index_elements=[relationship_evidence.c.relationship_id,
                                    relationship_evidence.c.finding_id])
                .returning(relationship_evidence.c.finding_id)
            ).scalar_one_or_none()
            if written is not None:
                report.evidence_written += 1

    return report


def record_decisions(routing, *, run_id: str | None,
                     document_id: int | None) -> int:
    """Persist every classification behind a routing outcome.

    Including — especially — the ones that caused a document NOT to be analysed.
    Without this row, "why was this source skipped?" has no answer.
    """
    if not routing or not routing.decisions:
        return 0
    rows = [{
        "run_id": run_id, "document_id": document_id,
        "decision_type": d.decision_type, "label": d.label,
        "confidence": round(d.confidence, 4), "margin": round(d.margin, 4),
        "probabilities": d.probabilities or None,
        "provider": d.provider, "model": d.model, "latency_ms": d.latency_ms,
        "route": routing.route, "route_reason": routing.reason,
        "degraded": d.degraded,
    } for d in routing.decisions.values()]
    with engine().begin() as conn:
        conn.execute(insert(decisions), rows)
    return len(rows)


def record_contradictions(items) -> int:
    """Store detected contradictions. Both findings are kept; neither wins."""
    if not items:
        return 0
    written = 0
    with engine().begin() as conn:
        for c in items:
            res = conn.execute(
                pg_insert(contradictions)
                .values(finding_a_id=c.finding_a_id, finding_b_id=c.finding_b_id,
                        kind=c.kind, detail=c.detail,
                        detection_method=c.detection_method)
                .on_conflict_do_nothing(
                    index_elements=[contradictions.c.finding_a_id,
                                    contradictions.c.finding_b_id,
                                    contradictions.c.kind])
                .returning(contradictions.c.contradiction_id)
            ).scalar_one_or_none()
            if res is not None:
                written += 1
    return written
