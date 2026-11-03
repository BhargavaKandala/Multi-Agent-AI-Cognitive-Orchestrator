"""Knowledge extraction — the model proposes, validation disposes.

The only place in the system where a language model's output becomes durable
fact. Everything it emits is a CANDIDATE until `schemas.py` accepts it.

Division of labour, deliberately strict:
  * the model does the reading — isolating claims from prose is genuinely a
    language task and nothing deterministic does it well;
  * validation, normalisation and persistence are code — because identity,
    provenance and storage must behave identically every time.

Extraction is per-document. A finding belongs to exactly one document, because
that document is its provenance. Anything synthesised across documents is not a
finding; it is a conclusion, and conclusions live in briefs.
"""

from __future__ import annotations

import hashlib

import os

from dotenv import load_dotenv
from pydantic import ValidationError

from .schemas import (ExtractedFinding, ExtractedRelationship, ExtractionResult,
                      FINDING_TYPES, PREDICATES, ValidationReport)

load_dotenv()

# How much of a document the extractor reads. Findings concentrate in the body,
# and a longer window costs CPU linearly on a local model.
EXTRACT_CHARS = int(os.getenv("EXTRACT_CHARS", "4000"))
MAX_FINDINGS_PER_DOC = int(os.getenv("MAX_FINDINGS_PER_DOC", "8"))

_PROMPT = """You are extracting structured facts from a source document.

Extract each distinct factual claim the document ACTUALLY STATES. For each one:
  - finding_type: one of {types}
  - statement: one self-contained sentence, in your own words, stating the fact.
    It must stand alone without the document. Include figures and names.
  - entities: the organisations, people, programmes or places named IN THAT CLAIM
  - locations: fill the MOST SPECIFIC level the claim actually names.
      * If it names a state, district or city, you MUST fill that field.
        "country": "India" on its own is almost never the right answer — every
        claim in this corpus is about India, so country alone carries no
        information and makes the claim unmappable.
      * Put the state in "state", the city in "city". Fill country as well.
      * Only country-level is correct when the claim genuinely concerns the
        whole country ("the national policy applies across India").
      * Omit locations entirely if the claim names no place at all. An empty
        list is better than a wrong or vague one.
    Examples:
      "Tamil Nadu raised its education budget"
          -> {{"country": "India", "state": "Tamil Nadu"}}
      "The UGC issued a notice from New Delhi"
          -> {{"country": "India", "state": "Delhi", "city": "New Delhi"}}
      "Enrolment rose nationwide"
          -> {{"country": "India"}}
  - event_date: YYYY-MM-DD, only if the claim gives a date
  - confidence: 0-1, how plainly the document states it

Also extract relationships between named entities, using only these predicates:
{predicates}

RULES, all of them mandatory:
  - Extract ONLY what the document states. Do not infer, conclude or generalise.
  - If the document does not support a claim, do not produce it. Returning
    nothing is a correct answer for a document with no extractable facts.
  - Do not describe the document ("this article discusses..."). Extract facts.
  - At most {max_findings} findings. Prefer the most specific ones.

Document title: {title}
Source: {source}

Document text:
\"\"\"
{text}
\"\"\"
"""


def prompt_fingerprint() -> str:
    """Identity of the extraction prompt currently in force.

    Hashed from the template text, so it tracks the prompt automatically. A
    hand-maintained version number is one `git commit` away from being wrong,
    and a provenance field that is quietly wrong is worse than one that is
    absent: it asserts that two claims were made the same way when they were
    not.
    """
    return hashlib.sha256(_PROMPT.encode("utf-8")).hexdigest()[:16]


def extract_from_document(*, title: str, source: str, text: str,
                          llm=None) -> tuple[ExtractionResult, ValidationReport,
                                             str]:
    """Extract candidate knowledge from one document.

    Returns (result, report, model_name). The report records what was rejected
    and why — a run where most proposals fail validation is a broken prompt, and
    that must be visible rather than inferred from a low finding count.

    Never raises on model failure: extraction is an enhancement to a run, not a
    precondition for it.
    """
    from engine import EXTRACTOR_MODEL, extractor_llm

    model = llm or extractor_llm
    model_name = EXTRACTOR_MODEL
    report = ValidationReport()

    prompt = _PROMPT.format(
        types=", ".join(FINDING_TYPES),
        predicates=", ".join(PREDICATES),
        max_findings=MAX_FINDINGS_PER_DOC,
        title=(title or "")[:200],
        source=(source or "")[:100],
        text=(text or "")[:EXTRACT_CHARS],
    )

    try:
        # json_schema constrains generation with a grammar, which small local
        # models follow far more reliably than tool-calling. Sprint 1 of v1
        # established this; the same applies here.
        structured = model.with_structured_output(ExtractionResult,
                                                  method="json_schema")
        raw = structured.invoke(prompt)
    except Exception as exc:
        report.reject("extraction", f"{type(exc).__name__}: {str(exc)[:120]}")
        return ExtractionResult(), report, model_name

    if raw is None:
        report.reject("extraction", "model returned no structured output")
        return ExtractionResult(), report, model_name

    return _validate(raw, report), report, model_name


def _validate(raw: ExtractionResult, report: ValidationReport) -> ExtractionResult:
    """Re-validate item by item so one bad row cannot lose the good ones.

    `with_structured_output` already applied the schema to the whole object, but
    a model can satisfy the grammar and still produce a statement that is
    meta-commentary or a self-referential relationship. Those checks live on the
    individual models, so each item is re-run through its own validator and
    failures are dropped individually rather than taking the batch with them.
    """
    findings: list[ExtractedFinding] = []
    for item in (raw.findings or [])[:MAX_FINDINGS_PER_DOC]:
        report.proposed_findings += 1
        try:
            findings.append(ExtractedFinding.model_validate(item.model_dump()))
            report.accepted_findings += 1
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            report.reject("finding", str(first.get("msg", "invalid"))[:110])

    # A relationship whose endpoints are not entities of some accepted finding
    # is unanchored: nothing in the stored evidence mentions them, so there is
    # no provenance for the edge. Dropping it is the provenance rule enforced.
    named = {e.name.lower() for f in findings for e in f.entities}
    relationships: list[ExtractedRelationship] = []
    for item in (raw.relationships or []):
        report.proposed_relationships += 1
        try:
            rel = ExtractedRelationship.model_validate(item.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            report.reject("relationship", str(first.get("msg", "invalid"))[:110])
            continue
        if rel.subject.lower() not in named or rel.object.lower() not in named:
            report.reject("relationship",
                          f"endpoints not present in any extracted finding "
                          f"({rel.subject[:30]} -> {rel.object[:30]})")
            continue
        relationships.append(rel)
        report.accepted_relationships += 1

    return ExtractionResult(findings=findings, relationships=relationships)
