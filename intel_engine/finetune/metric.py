"""The extraction metric: score a predicted extraction against a reference.

**CALLS NO MODEL.** The whole experiment is "does a fine-tune beat the prompt-only
baseline?", and that question is only answerable if the measuring instrument is
fixed. A model-graded comparison would be measuring the grader.

HOW CLAIMS ARE MATCHED

Not by string similarity with a threshold — a wrong threshold silently decides
the outcome, and nobody would see it. Instead this reuses `statement_key()` and
`name_key()` from `intelligence/normalise.py`: the project's existing, already
deterministic, already tested identity functions. The same rules that decide
whether two stored claims are the same claim decide whether a prediction matched
the reference. That consistency is the point — a model is scored by the same
definition of sameness the database uses.

WHAT IS MEASURED

  schema_validity   does the output parse and conform at all? A model that emits
                    invalid JSON is worse than useless downstream, so this is
                    reported separately and never averaged away.
  claim_f1          precision and recall over claim identity
  type_accuracy     of the claims that matched, how many got the type right
  entity_f1         precision and recall over the organisations named

Reported individually, never as one blended number. A fine-tune that improves
recall while destroying schema validity is a regression, and a single score
would hide that.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from intelligence.normalise import name_key, statement_key
from intelligence.schemas import FINDING_TYPES


@dataclass
class ExtractionScore:
    schema_valid: bool = False
    schema_error: str | None = None
    claims_predicted: int = 0
    claims_reference: int = 0
    claims_matched: int = 0
    types_correct: int = 0
    entities_predicted: int = 0
    entities_reference: int = 0
    entities_matched: int = 0
    invalid_types: list[str] = field(default_factory=list)

    @staticmethod
    def _f1(matched: int, predicted: int, reference: int) -> tuple[float, float, float]:
        p = matched / predicted if predicted else 0.0
        r = matched / reference if reference else 0.0
        f = (2 * p * r / (p + r)) if (p + r) else 0.0
        return p, r, f

    @property
    def claim_prf(self) -> tuple[float, float, float]:
        return self._f1(self.claims_matched, self.claims_predicted,
                        self.claims_reference)

    @property
    def entity_prf(self) -> tuple[float, float, float]:
        return self._f1(self.entities_matched, self.entities_predicted,
                        self.entities_reference)

    @property
    def type_accuracy(self) -> float:
        """Over MATCHED claims only.

        Scoring types over unmatched claims would conflate two different
        failures — finding the wrong claim, and finding the right claim and
        mislabelling it — and they call for different fixes.
        """
        return (self.types_correct / self.claims_matched
                if self.claims_matched else 0.0)

    def as_dict(self) -> dict:
        cp, cr, cf = self.claim_prf
        ep, er, ef = self.entity_prf
        return {
            "schema_valid": self.schema_valid,
            "schema_error": self.schema_error,
            # EXACT-match over claim identity. A meaningful floor, but it
            # cannot be the primary metric: `statement_key` is a lossy grouping
            # key, so two correct extractions worded differently score zero.
            "claim_exact_precision": round(cp, 4),
            "claim_exact_recall": round(cr, 4),
            "claim_exact_f1": round(cf, 4),
            "type_accuracy": round(self.type_accuracy, 4),
            "entity_precision": round(ep, 4),
            "entity_recall": round(er, 4),
            "entity_f1": round(ef, 4),
            "counts": {
                "claims_predicted": self.claims_predicted,
                "claims_reference": self.claims_reference,
                "claims_matched": self.claims_matched,
                "entities_predicted": self.entities_predicted,
                "entities_reference": self.entities_reference,
                "entities_matched": self.entities_matched,
            },
            "invalid_types": self.invalid_types,
        }


def _parse(raw: str) -> tuple[list[dict] | None, str | None]:
    """Pull the claim list out of a model's output. Strict.

    A model that needs its output repaired before it can be scored has failed
    the task — downstream code would have to repair it too. So this accepts the
    documented shape and nothing else.
    """
    if not raw or not raw.strip():
        return None, "empty output"
    text = raw.strip()
    # Tolerate a fenced code block, because that is a formatting habit rather
    # than a malformed answer. Nothing beyond that is repaired.
    if text.startswith("```"):
        parts = text.split("```")
        text = parts[1] if len(parts) > 1 else text
        if text.lstrip().startswith("json"):
            text = text.lstrip()[4:]
    try:
        obj = json.loads(text)
    except Exception as exc:                                   # noqa: BLE001
        return None, f"not valid JSON: {exc}"
    if not isinstance(obj, dict):
        return None, f"top level is {type(obj).__name__}, expected object"
    claims = obj.get("claims")
    if not isinstance(claims, list):
        return None, "missing a 'claims' list"
    for c in claims:
        if not isinstance(c, dict):
            return None, "a claim is not an object"
        if not c.get("statement"):
            return None, "a claim has no statement"
    return claims, None


def _entities(claims: list[dict]) -> set[str]:
    out: set[str] = set()
    for c in claims:
        ents = c.get("entities") or []
        if isinstance(ents, str):
            ents = [ents]
        for e in ents:
            key = name_key(str(e))
            if key:
                out.add(key)
    return out


def score_one(predicted_raw: str, reference_raw: str) -> ExtractionScore:
    """Score one prediction against its reference. Deterministic."""
    s = ExtractionScore()

    ref_claims, ref_err = _parse(reference_raw)
    if ref_claims is None:
        # The reference itself is broken, which is a dataset bug rather than a
        # model result. Loud rather than silently scoring zero.
        raise ValueError(f"reference is not scoreable: {ref_err}")

    pred_claims, err = _parse(predicted_raw)
    s.claims_reference = len(ref_claims)
    if pred_claims is None:
        s.schema_valid = False
        s.schema_error = err
        s.entities_reference = len(_entities(ref_claims))
        return s

    s.schema_valid = True
    s.claims_predicted = len(pred_claims)

    # Claim identity via the project's own key function, so "the same claim"
    # means here exactly what it means in the database.
    ref_by_key: dict[str, dict] = {}
    for c in ref_claims:
        ref_by_key.setdefault(statement_key(str(c["statement"])), c)

    used: set[str] = set()
    for c in pred_claims:
        ptype = str(c.get("type") or "")
        if ptype and ptype not in FINDING_TYPES:
            s.invalid_types.append(ptype)
        key = statement_key(str(c["statement"]))
        if key in ref_by_key and key not in used:
            used.add(key)
            s.claims_matched += 1
            if ptype and ptype == ref_by_key[key].get("type"):
                s.types_correct += 1

    pred_e, ref_e = _entities(pred_claims), _entities(ref_claims)
    s.entities_predicted = len(pred_e)
    s.entities_reference = len(ref_e)
    s.entities_matched = len(pred_e & ref_e)
    return s


def aggregate(scores: list[ExtractionScore]) -> dict:
    """Combine per-example scores into one report.

    Totals are summed before dividing — a macro-average over examples would let
    one example with a single claim count as much as one with twenty, which
    would make the headline number mostly noise at this sample size.
    """
    if not scores:
        return {"examples": 0, "note": "nothing to score"}

    valid = [s for s in scores if s.schema_valid]
    total = ExtractionScore()
    for s in valid:
        total.claims_predicted += s.claims_predicted
        total.claims_reference += s.claims_reference
        total.claims_matched += s.claims_matched
        total.types_correct += s.types_correct
        total.entities_predicted += s.entities_predicted
        total.entities_reference += s.entities_reference
        total.entities_matched += s.entities_matched
    # Reference claims from invalid outputs still count against recall: the
    # model was asked for them and produced nothing usable.
    for s in scores:
        if not s.schema_valid:
            total.claims_reference += s.claims_reference
            total.entities_reference += s.entities_reference

    cp, cr, cf = total.claim_prf
    ep, er, ef = total.entity_prf
    return {
        "examples": len(scores),
        "schema_valid": len(valid),
        "schema_validity_rate": round(len(valid) / len(scores), 4),
        "claim_exact_precision": round(cp, 4),
        "claim_exact_recall": round(cr, 4),
        "claim_exact_f1": round(cf, 4),
        # Did the model extract roughly the right NUMBER of claims? 1.0 is
        # parity; below means it under-extracted, above means it padded.
        # Separate from identity, because volume and correctness are different
        # failures with different fixes.
        "claim_count_ratio": round(
            total.claims_predicted / total.claims_reference, 4)
        if total.claims_reference else 0.0,
        "type_accuracy": round(total.type_accuracy, 4),
        "entity_precision": round(ep, 4),
        "entity_recall": round(er, 4),
        "entity_f1": round(ef, 4),
        "invalid_type_count": sum(len(s.invalid_types) for s in scores),
        "counts": total.as_dict()["counts"],
        "note": ("Micro-averaged. Reference claims from schema-invalid outputs "
                 "count against recall, because the model was asked for them "
                 "and produced nothing usable."),
        "metric_note": (
            "entity_f1 is the primary metric: entity identity is canonical "
            "here, folded by the same name_key() the database uses. "
            "claim_exact_f1 requires exact wording agreement after lossy "
            "normalisation, so it is a floor rather than a measure of quality "
            "- two correct extractions phrased differently score zero on it."),
    }
