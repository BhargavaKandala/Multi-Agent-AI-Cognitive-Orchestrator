"""Deterministic normalisation — entity canonicalisation and statement keys.

NO MODEL RUNS IN THIS FILE. Every function here is pure and testable, which is
the point: whether "MoE" and "Ministry of Education" are the same actor is a
question that must have the same answer every time it is asked. A model asked
twice may not agree with itself, and a knowledge base whose identity rules drift
is not a knowledge base.

Sprint 2 proved the need with real output: one run split the same actor across
"Government of India" (9 mentions), "Indian government" (7) and "India
government" (3). The evidence map showed three actors where there was one.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

# ---------------------------------------------------------------------------
# Key construction
# ---------------------------------------------------------------------------

# Legal and structural suffixes that do not distinguish one organisation from
# another in this domain.
_DROP_WORDS = {
    "the", "of", "and", "for", "a", "an",
    "ltd", "limited", "pvt", "private", "inc", "corp", "corporation",
}

# Jurisdiction qualifiers. Removed only when something else remains, so
# "Ministry of Education, Government of India" collapses onto "Ministry of
# Education" — while "Government of India" itself keeps them and stays a real
# entity. Removing them unconditionally produced an EMPTY key for the latter,
# which would have merged every jurisdiction-only name into one entity.
_JURISDICTION = {"government", "india", "indian", "union", "central"}

# Surface variants that mean the same administrative thing.
_CANON_REPLACEMENTS = [
    (r"\bgovt\.?\b", "government"),
    (r"\bdept\.?\b", "department"),
    (r"\bmin\.?\b", "ministry"),
    (r"\buniv\.?\b", "university"),
    (r"\bnat\.?\b", "national"),
    (r"\bintl\.?\b", "international"),
    (r"\borgn?\.?\b", "organisation"),
    (r"\borganization\b", "organisation"),   # spelling, not a different word
    (r"\bprogram\b", "programme"),
    # Adjective and noun forms of a jurisdiction are the same jurisdiction;
    # without this "Indian government" and "Government of India" stay separate.
    (r"\bindian\b", "india"),
]

# Known acronyms for this domain. Deliberately a SHORT, CURATED list rather than
# an inferred one: guessing that an acronym expands to a particular name is
# exactly the kind of plausible-but-wrong merge that corrupts a knowledge base.
# An unknown acronym stays its own entity, which is recoverable; a wrong merge
# is not.
_ACRONYMS = {
    "moe": "ministry education",
    "mhrd": "ministry human resource development",
    "ugc": "university grants commission",
    "aicte": "all india council technical education",
    "ncert": "national council educational research training",
    "cbse": "central board secondary education",
    "nep": "national education policy",
    "aishe": "all india survey higher education",
    "goi": "government india",
    "gov of india": "government india",
    "pib": "press information bureau",
    "dsel": "department school education literacy",
    "dohe": "department higher education",
}


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c))


def name_key(name: str) -> str:
    """Fold a surface form into a comparison key.

    Lowercase, accent-stripped, punctuation-free, filler-word-free, sorted-stable
    word order preserved. Two spellings of one actor should produce one key;
    two genuinely different actors should not.
    """
    if not name:
        return ""
    text = _strip_accents(str(name)).lower().strip()

    # A bare acronym expands before anything else, so "MoE" and "Ministry of
    # Education" converge rather than differing by every word.
    bare = re.sub(r"[^a-z]", "", text)
    if bare in _ACRONYMS:
        text = _ACRONYMS[bare]

    for pattern, repl in _CANON_REPLACEMENTS:
        text = re.sub(pattern, repl, text)

    # Parenthetical asides are qualifiers, not identity: "UGC (New Delhi)".
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)

    words = [w for w in text.split() if w and w not in _DROP_WORDS]

    # Drop jurisdiction qualifiers only if a distinguishing core survives.
    core = [w for w in words if w not in _JURISDICTION]
    if core:
        words = core

    # Sorted, so word order cannot split one actor in two: "Education Ministry"
    # and "Ministry of Education" are the same body, and "Government of India"
    # and "Indian government" differ only in arrangement.
    return " ".join(sorted(set(words)))[:160]


def statement_key(statement: str) -> str:
    """A grouping key for candidate-duplicate claims.

    Lossy ON PURPOSE. Two sources reporting the same fact rarely use the same
    words, so the key keeps only the shape of the claim: significant words,
    alphabetically ordered, with numbers preserved because a number is usually
    the substance of the claim and a differing number means a DIFFERENT claim
    (and possibly a contradiction, which must not be silently merged away).
    """
    if not statement:
        return ""
    text = _strip_accents(statement.lower())
    # Keep digits together with their scale word: "36,006 crore" is one fact.
    text = re.sub(r"[^a-z0-9%.\s]", " ", text)
    tokens = [t.strip(".") for t in text.split() if len(t.strip(".")) > 2]
    stop = {"the", "and", "for", "with", "that", "this", "from", "has", "have",
            "was", "were", "will", "been", "are", "its", "their", "which",
            "said", "says", "also", "under", "over", "into", "than", "then"}
    keep = sorted({t for t in tokens if t not in stop})
    if not keep:
        return ""
    return hashlib.sha1(" ".join(keep).encode("utf-8")).hexdigest()[:40]


def canonical_form(name: str) -> str:
    """The display spelling for an entity: tidied, but the source's own words.

    Normalisation decides identity; it does not get to rewrite what the source
    said. The canonical name is the surface form with whitespace and stray
    punctuation cleaned, never an expansion the source did not use.
    """
    cleaned = re.sub(r"\s+", " ", str(name or "")).strip(" .,;:\"'")
    return cleaned[:200]


def merge_candidates(names: list[str]) -> dict[str, list[str]]:
    """Group surface forms by key. Used by tests and by the entity repository."""
    groups: dict[str, list[str]] = {}
    for n in names:
        groups.setdefault(name_key(n), []).append(n)
    return groups


# ---------------------------------------------------------------------------
# Numeric extraction — the basis of contradiction detection
# ---------------------------------------------------------------------------

# Indian numbering is not optional here: budgets in this domain are quoted in
# crore and lakh far more often than in millions.
_SCALES = {"crore": 1e7, "lakh": 1e5, "million": 1e6, "billion": 1e9,
           "trillion": 1e12, "thousand": 1e3}

_NUM_RE = re.compile(
    r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*(crore|lakh|million|billion|trillion|thousand)?",
    re.I)


def numbers_in(statement: str) -> list[float]:
    """Absolute numeric values mentioned in a claim, scale words applied.

    "Rs 36,006 crore" and "Rs 360.06 billion" are the same quantity and must
    compare equal, or every cross-source funding figure looks like a conflict.
    """
    out: list[float] = []
    for raw, scale in _NUM_RE.findall(statement or ""):
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        if scale:
            value *= _SCALES[scale.lower()]
        out.append(value)
    return out
