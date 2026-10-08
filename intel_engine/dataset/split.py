"""Train/validation splitting, deduplication, and the refusal to pretend.

TWO RULES, BOTH NON-NEGOTIABLE.

**Split by DOCUMENT, never by example.** Several examples can derive from one
document — a document with four extracted claims produces four examples. Split
those at the example level and the same source text lands in both train and
validation, so the model is evaluated on text it was trained on. The score comes
out high and means nothing. This is the leakage check the Sprint 9 brief calls
for, and the only robust way to pass it is to make the unit of splitting the
document itself.

**Refuse a split that cannot mean anything.** With three source documents, any
split either puts one in validation — a 33% sample, statistically empty — or
leaves training with nothing. Producing it anyway and labelling it a dataset is
how a worthless benchmark gets taken seriously. So below the declared floor this
returns `usable: False` and an explanation, and still writes the examples out as
a single unsplit pool, because the examples themselves are fine; it is the
*split* that is not supportable.

The assignment is deterministic: a hash of the document id, not a random
shuffle. Re-exporting the same corpus must reproduce the same split, or no
comparison across exports is valid.
"""
from __future__ import annotations

import hashlib

from . import quality

VALIDATION_FRACTION = 0.2


def _bucket(document_id: int, salt: str) -> float:
    """Stable 0..1 position for a document. Deterministic across processes.

    Python's `hash()` is salted per process and would give a different split on
    every run, which would silently break reproducibility — so sha1 it is.
    """
    h = hashlib.sha1(f"{salt}:{document_id}".encode()).hexdigest()
    return int(h[:8], 16) / 0xFFFFFFFF


def dedupe(examples: list[dict]) -> tuple[list[dict], int]:
    """Drop examples whose input+output are byte-identical.

    Hash-based and exact. Near-duplicate detection would need a similarity
    threshold, and a wrong threshold silently deletes legitimate variety, so
    this stays exact and says how many it removed.
    """
    seen: set[str] = set()
    kept: list[dict] = []
    dropped = 0
    for ex in examples:
        key = hashlib.sha256(
            (ex.get("input", "") + "\x00" + ex.get("output", "")).encode("utf-8")
        ).hexdigest()
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        kept.append(ex)
    return kept, dropped


def split(examples: list[dict], *, salt: str = "v1",
          validation_fraction: float = VALIDATION_FRACTION) -> dict:
    """Assign examples to train/validation by document. Never leaks.

    Returns a report including `usable`, which is False when the corpus is too
    small for the split to carry meaning.
    """
    doc_ids = sorted({ex["document_id"] for ex in examples
                      if ex.get("document_id") is not None})
    n_docs, n_ex = len(doc_ids), len(examples)

    too_few_docs = n_docs < quality.MIN_DOCUMENTS_FOR_SPLIT
    too_few_examples = n_ex < quality.MIN_EXAMPLES_FOR_SPLIT
    usable = not (too_few_docs or too_few_examples)

    reasons = []
    if too_few_docs:
        reasons.append(
            f"only {n_docs} distinct source documents "
            f"(floor is {quality.MIN_DOCUMENTS_FOR_SPLIT}) — a validation set "
            f"drawn from this few documents measures the documents, not the model")
    if too_few_examples:
        reasons.append(
            f"only {n_ex} examples (floor is {quality.MIN_EXAMPLES_FOR_SPLIT})")

    if not usable:
        # The examples are fine; the split is not. Hand back one pool and say so.
        return {
            "usable": False,
            "reasons": reasons,
            "train": examples,
            "validation": [],
            "pooled": True,
            "documents": n_docs,
            "examples": n_ex,
            "leakage": False,          # vacuously true: validation is empty
            "note": ("Written as a single unsplit pool. The examples are usable "
                     "as examples; the SPLIT is what this corpus cannot yet "
                     "support."),
        }

    validation_docs = {d for d in doc_ids
                       if _bucket(d, salt) < validation_fraction}
    # Never let validation take everything, however the hashes fall.
    if len(validation_docs) >= n_docs:
        validation_docs = set(sorted(validation_docs)[:max(1, n_docs // 5)])

    train = [ex for ex in examples if ex["document_id"] not in validation_docs]
    val = [ex for ex in examples if ex["document_id"] in validation_docs]

    train_docs = {ex["document_id"] for ex in train}
    val_docs = {ex["document_id"] for ex in val}
    overlap = train_docs & val_docs

    return {
        "usable": True,
        "reasons": [],
        "train": train,
        "validation": val,
        "pooled": False,
        "documents": n_docs,
        "examples": n_ex,
        "train_documents": len(train_docs),
        "validation_documents": len(val_docs),
        # The check itself, reported rather than assumed.
        "leakage": bool(overlap),
        "leaked_documents": sorted(overlap),
        "salt": salt,
        "note": ("Split by document with a stable hash, so re-exporting the "
                 "same corpus reproduces the same split."),
    }
