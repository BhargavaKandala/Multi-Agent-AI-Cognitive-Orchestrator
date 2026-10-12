"""The persistent intelligence layer.

    QUERY → RETRIEVE → CLASSIFY → ANALYSE → EXTRACT → NORMALISE → STORE
          → RETRIEVE → VERIFY → ANSWER

This package owns EXTRACT, NORMALISE, STORE and VERIFY. CLASSIFY belongs to
`decision`; RETRIEVE and ANALYSE are the existing pipeline.

  schemas.py      validated contracts — a model proposes, these dispose
  extract.py      the one model call, per document
  normalise.py    deterministic identity: entity keys, statement keys, numbers
  persist.py      writes with every reference resolved
  corroborate.py  deterministic support counting and contradiction detection

Two invariants hold across all of it:

  PROVENANCE. Every finding carries its document. Every relationship carries the
  findings that support it. The schema makes an unsourced claim unstorable
  rather than merely discouraged.

  DETERMINISM WHERE IT COUNTS. Identity, corroboration and contradiction never
  ask a model. Whether two spellings are one actor must have the same answer
  every time, and a knowledge base whose identity rules drift is not one.
"""

from .semantic import (SIMILARITY_FLOOR, SemanticMatch,  # noqa: F401
                       SemanticReport, compare as semantic_compare,
                       numbers_agree)
from .corroborate import (DATE_DIVERGENCE, SELF_NUMERIC,  # noqa: F401
                          SELF_DATE_DIVERGENCE, NUMERIC_MISMATCH,
                          candidate_pairs)
from .corroborate import (CONTRADICTED, INDEPENDENT, MULTI, SINGLE,
                          Contradiction, Corroboration, assess, assess_all,
                          detect, group_by_key)
from .extract import extract_from_document
from .normalise import (canonical_form, merge_candidates, name_key, numbers_in,
                        statement_key)
from .persist import (PersistReport, persist_extraction, record_contradictions,
                      record_decisions, resolve_entity)
from .schemas import (ENTITY_TYPES, FINDING_TYPES, PREDICATES,
                      ExtractedFinding, ExtractionResult, ValidationReport)

__all__ = [
    "extract_from_document",
    "name_key", "statement_key", "canonical_form", "numbers_in",
    "merge_candidates",
    "persist_extraction", "record_decisions", "record_contradictions",
    "resolve_entity", "PersistReport",
    "assess", "assess_all", "detect", "group_by_key", "semantic_compare", "SIMILARITY_FLOOR",
    "SemanticMatch", "SemanticReport", "numbers_agree", "DATE_DIVERGENCE", "SELF_NUMERIC",
    "SELF_DATE_DIVERGENCE", "NUMERIC_MISMATCH", "candidate_pairs",
    "Corroboration", "Contradiction",
    "SINGLE", "MULTI", "INDEPENDENT", "CONTRADICTED",
    "ExtractionResult", "ExtractedFinding", "ValidationReport",
    "FINDING_TYPES", "ENTITY_TYPES", "PREDICATES",
]
