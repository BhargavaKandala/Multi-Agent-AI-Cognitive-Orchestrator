"""Semantic corroboration — agreement between differently-worded claims.

THE PROBLEM THIS SOLVES, AND THE ONE IT MUST NOT CREATE

`statement_key` corroboration requires near-identical wording. Measured on live
data: 120 claims across 25 documents, **zero matches**. Two sources stating the
same fact in their own words never grouped, so `independently_corroborated`
could only detect near-verbatim agreement — which is syndication, not
confirmation.

The dangerous fix is the obvious one. Loosen the matching and the system starts
asserting that two sources confirm each other when they are saying different
things. **In a project whose entire claim is that support is counted honestly,
inventing confirmation is far worse than under-reporting it.** So this module is
built to be hard to fool, and four rules do that work:

  1. **A high similarity floor**, set to err toward silence rather than tuned
     to produce pleasing numbers. It HAS now been calibrated with `--sweep`
     over 312 claims, and the finding is negative: every pair admitted at every
     usable floor was a false positive, and a false positive even outscored a
     true agreement. See `SIMILARITY_FLOOR` for the figures. The default is now
     0.95, which admits nothing, so this module asserts no corroboration it
     cannot support — it is an inspection tool, not a signal.
  2. **Different sources required.** One outlet agreeing with itself is not
     corroboration, and this is the same rule the deterministic version uses.
  3. **NUMBERS MUST AGREE.** Two similar claims with conflicting figures are a
     CONTRADICTION, not corroboration. Without this check, "funding rose to
     ₹36,006 crore" and "funding rose to ₹12,000 crore" would corroborate each
     other, which is the exact opposite of the truth. This is the single most
     important guard here.
  4. **The evidence is always returned.** Every match carries both statements,
     both sources, and the similarity score, so a reader can overrule it. A
     boolean with no evidence behind it is an assertion, not a measurement.

NO MODEL IS CALLED HERE. Vectors are read from storage; the comparison is
arithmetic. The embedding happens once, elsewhere, at write time.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from .normalise import numbers_in

# How similar two statements must be before they are treated as the same claim.
#
# **CALIBRATED, AND THE RESULT IS NEGATIVE. READ THIS BEFORE TRUSTING A MATCH.**
#
# Measured on 312 embedded claims across different sources (`--sweep`), then on
# hand-picked pairs against the production embedder:
#
#   floor   admitted   of which genuinely the same claim
#   0.95           0   —
#   0.92           0   —
#   0.90           1   0
#   0.88           2   0
#   0.85           7   0
#
# Every pair admitted at every usable floor was a FALSE POSITIVE, and they share
# a shape: same subject, different assertion. "NEP 2020 gives importance to
# foundational literacy" and "NEP 2020 is a policy that claims to bring about
# changes" scored 0.942 — they are not the same claim.
#
# The cause is confirmed, not guessed: the shared subject phrase dominates the
# vector. Stripping it drops similarity by 0.14–0.29. But that fix was tested
# and REJECTED, because it does not separate the classes either —
#
#   false positive, subject stripped : 0.769
#   true agreement,  subject stripped : 0.800
#
# 0.03 apart is noise. And whole-statement the ordering is actually INVERTED: a
# false positive scored 0.942 against a true agreement's 0.937. **When the
# wrong answer outranks the right one, no threshold works.** The failure is not
# miscalibration, it is non-separation, so raising, lowering or tuning this
# number cannot fix it.
#
# What this module is therefore for: INSPECTION, not assertion. The default sits
# at 0.95, where it admits nothing, so the shipped behaviour asserts no
# corroboration it cannot support. Lower it deliberately, read the pairs, and
# treat every one as a candidate for human review. The deterministic
# `statement_key` path remains the only authoritative corroboration signal, and
# nothing downstream — not scoring, not grading, not the corroboration report —
# reads this module.
#
# Doing this properly needs the predicate compared against a labelled set, which
# is the frozen evaluation set `docs/STATE.md` keeps naming as the prerequisite.
SIMILARITY_FLOOR = float(os.getenv("SEMANTIC_CORROBORATION_FLOOR", "0.95"))

# Relative tolerance for figures appearing in both statements. Matches the
# deterministic path, so rounding and restatement ("36,006 crore" vs "about
# 36,000 crore") do not read as disagreement.
NUMERIC_TOLERANCE = 0.02

AGREES = "agrees"
CONFLICTS = "conflicts"


def cosine(a, b) -> float:
    """Cosine similarity. 0.0 for an absent, empty or mismatched vector.

    No numpy: a few hundred 768-dimension comparisons are milliseconds in pure
    Python, and numpy is a compiled extension on a machine where Smart App
    Control has already revoked one.
    """
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = na = nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / ((na ** 0.5) * (nb ** 0.5))


def _is_year(value: float) -> bool:
    """Is this number being used as a calendar year rather than a quantity?

    Deliberately narrow: a whole number in a plausible calendar range. A real
    quantity that happens to look like a year ("2020 teachers") is then held to
    exact match, which errs toward reporting no agreement — the safe direction
    for a module whose entire risk is inventing corroboration.
    """
    return float(value).is_integer() and 1900 <= value <= 2100


def numbers_agree(a: str, b: str) -> bool:
    """Do the figures in two statements agree, where both state figures?

    Returns True when there is nothing to disagree about — one or both
    statements carrying no numbers is not evidence of conflict.

    This is rule 3, and it is what stops the whole module from asserting that
    two claims with contradictory figures support each other.
    """
    na, nb = numbers_in(a or ""), numbers_in(b or "")
    if not na or not nb:
        return True
    for x in na:
        for y in nb:
            if x == y:
                return True
            # A year is an IDENTIFIER, not a quantity, so proportional
            # tolerance is meaningless for it. Measured failure: the "UGC
            # (Promotion of Equity) Regulations, 2012" and the "...2026" were
            # reported as agreeing, because |2012-2026| / 2026 is 0.69% and
            # slipped under the tolerance below. They are different
            # instruments. Years must match exactly or not at all.
            if _is_year(x) or _is_year(y):
                continue
            bigger = max(abs(x), abs(y)) or 1.0
            if abs(x - y) / bigger <= NUMERIC_TOLERANCE:
                return True
    return False


@dataclass
class SemanticMatch:
    """Two claims that mean the same thing, with the evidence for saying so."""
    finding_a_id: int
    finding_b_id: int
    similarity: float
    relation: str                   # agrees | conflicts
    statement_a: str = ""
    statement_b: str = ""
    source_a: str | None = None
    source_b: str | None = None
    document_a: int | None = None
    document_b: int | None = None

    def as_dict(self) -> dict:
        return {
            "finding_a_id": self.finding_a_id,
            "finding_b_id": self.finding_b_id,
            "similarity": round(self.similarity, 4),
            "relation": self.relation,
            "statement_a": self.statement_a,
            "statement_b": self.statement_b,
            "source_a": self.source_a,
            "source_b": self.source_b,
            "document_a": self.document_a,
            "document_b": self.document_b,
            # No "floor" here on purpose: a match does not know which floor
            # admitted it, and restating the module default would misreport any
            # comparison run at a different threshold. The REPORT carries it.
            "note": ("Matched by meaning, not wording. Both statements are "
                     "returned so the judgement can be overruled — a similarity "
                     "score without the text behind it is an assertion."),
        }


@dataclass
class SemanticReport:
    # The floor ACTUALLY APPLIED to this comparison, not the module default.
    # It reported the constant instead, so a report produced with floor=0.85
    # claimed 0.88 — a result misstating the threshold that produced it, which
    # is the same class of defect as a chart whose axis does not match its data.
    floor: float = SIMILARITY_FLOOR
    agreements: list[SemanticMatch] = field(default_factory=list)
    conflicts: list[SemanticMatch] = field(default_factory=list)
    compared: int = 0
    embedded: int = 0
    total: int = 0
    models: set = field(default_factory=set)

    def as_dict(self) -> dict:
        return {
            "floor": self.floor,
            "default_floor": SIMILARITY_FLOOR,
            "findings_total": self.total,
            "findings_embedded": self.embedded,
            "pairs_compared": self.compared,
            "semantically_corroborated": len(self.agreements),
            "semantic_conflicts": len(self.conflicts),
            "agreements": [m.as_dict() for m in self.agreements],
            "conflicts": [m.as_dict() for m in self.conflicts],
            "embedding_models": sorted(self.models),
            # More than one model means the scores are not comparable.
            "mixed_models": len(self.models) > 1,
            "note": ("Corroboration requires DIFFERENT sources and agreeing "
                     "figures. Similar claims whose numbers conflict are "
                     "reported as conflicts, never as support — otherwise "
                     "'funding rose to 36,006 crore' and 'funding rose to "
                     "12,000 crore' would corroborate each other."),
        }


def compare(rows: list[dict], *, floor: float | None = None) -> SemanticReport:
    """Find claims that mean the same thing across different sources.

    `rows` need: finding_id, statement, embedding, source_id, source_name,
    document_id, embedding_model. Rows without a vector are counted and skipped
    rather than silently ignored — an unembedded claim cannot corroborate
    anything, and the count is how you notice.
    """
    bar = SIMILARITY_FLOOR if floor is None else floor
    rep = SemanticReport(total=len(rows), floor=bar)

    usable = []
    for r in rows:
        if r.get("embedding"):
            usable.append(r)
            if r.get("embedding_model"):
                rep.models.add(r["embedding_model"])
    rep.embedded = len(usable)

    for i, a in enumerate(usable):
        for b in usable[i + 1:]:
            # Rule 2: one source agreeing with itself is not corroboration.
            if (a.get("source_id") is not None
                    and a.get("source_id") == b.get("source_id")):
                continue
            rep.compared += 1
            sim = cosine(a["embedding"], b["embedding"])
            if sim < bar:
                continue

            agree = numbers_agree(a.get("statement", ""), b.get("statement", ""))
            match = SemanticMatch(
                finding_a_id=a["finding_id"], finding_b_id=b["finding_id"],
                similarity=sim, relation=AGREES if agree else CONFLICTS,
                statement_a=a.get("statement", ""),
                statement_b=b.get("statement", ""),
                source_a=a.get("source_name"), source_b=b.get("source_name"),
                document_a=a.get("document_id"), document_b=b.get("document_id"))
            (rep.agreements if agree else rep.conflicts).append(match)

    rep.agreements.sort(key=lambda m: m.similarity, reverse=True)
    rep.conflicts.sort(key=lambda m: m.similarity, reverse=True)
    return rep
