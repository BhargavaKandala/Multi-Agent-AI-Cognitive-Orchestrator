"""Corroboration and contradiction — deterministic, and deliberately sceptical.

THE CENTRAL WARNING: three sources are not truth.

Syndication means one press release can appear on twenty sites. Counting those
as twenty confirmations is how an aggregator turns a single unverified claim
into apparent consensus. So corroboration here counts DISTINCT SOURCES, weighs
their independence, and reports the source identities alongside the number so a
reader can judge for themselves.

Four states a claim can be in:
  single_source            one source says it
  multi_source             several documents, but not independent (same source,
                           or identical text syndicated)
  independently_corroborated  distinct sources, distinct text
  contradicted             another source states something incompatible

No model runs in this file.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .normalise import numbers_in

SINGLE = "single_source"
MULTI = "multi_source"
INDEPENDENT = "independently_corroborated"
CONTRADICTED = "contradicted"

# Numeric claims within this relative distance are treated as the same figure —
# rounding and restatement ("36,006 crore" vs "about 36,000 crore") should not
# read as a conflict.
NUMERIC_TOLERANCE = 0.02


@dataclass
class Corroboration:
    """The support behind one normalised claim."""
    statement_key: str
    status: str
    finding_ids: list[int] = field(default_factory=list)
    document_ids: list[int] = field(default_factory=list)
    source_ids: list[int] = field(default_factory=list)
    source_names: list[str] = field(default_factory=list)
    publication_dates: list[str] = field(default_factory=list)
    # ONE content hash per DISTINCT document, keyed by document_id.
    #
    # This was a plain list appended once per finding, which made a document
    # contribute its hash as many times as it produced findings. Two findings
    # from a single document therefore looked like two documents sharing a
    # body, i.e. syndication. Because `syndicated` vetoes INDEPENDENT below,
    # that silently DEMOTED genuinely independent corroboration to
    # multi_source whenever one of the sources yielded two findings —
    # under-reporting real support, which is the costlier direction to be
    # wrong in here.
    doc_hashes: dict[int, str] = field(default_factory=dict)

    @property
    def supporting_source_count(self) -> int:
        """DISTINCT sources, not documents. The number that actually matters."""
        return len(set(self.source_ids))

    @property
    def supporting_document_count(self) -> int:
        return len(set(self.document_ids))

    @property
    def syndicated(self) -> bool:
        """Do several DOCUMENTS share one body? Then they are one report.

        Compares one hash per distinct document, so repeated findings from the
        same document can never be mistaken for a syndicated copy.
        """
        hashes = [h for h in self.doc_hashes.values() if h]
        return len(hashes) > len(set(hashes))

    def as_dict(self) -> dict:
        return {
            "statement_key": self.statement_key,
            "status": self.status,
            "supporting_source_count": self.supporting_source_count,
            "supporting_document_count": self.supporting_document_count,
            "supporting_source_ids": sorted(set(self.source_ids)),
            "supporting_source_names": sorted(set(self.source_names)),
            "finding_ids": self.finding_ids,
            "document_ids": sorted(set(self.document_ids)),
            "publication_dates": sorted(d for d in self.publication_dates if d),
            "syndicated": self.syndicated,
        }


def assess(rows: list[dict]) -> Corroboration:
    """Judge the support behind one group of same-key findings.

    `rows` are findings sharing a statement_key, each carrying its document and
    source identity. Grouping is the caller's job; judging is this function's.
    """
    if not rows:
        return Corroboration(statement_key="", status=SINGLE)

    c = Corroboration(statement_key=rows[0].get("statement_key", ""), status=SINGLE)
    for r in rows:
        c.finding_ids.append(r.get("finding_id"))
        if r.get("document_id") is not None:
            c.document_ids.append(r["document_id"])
        if r.get("source_id") is not None:
            c.source_ids.append(r["source_id"])
        if r.get("source_name"):
            c.source_names.append(r["source_name"])
        if r.get("published_date"):
            c.publication_dates.append(str(r["published_date"]))
        # Attributed to its document. A hash with no document cannot evidence
        # syndication *between* documents, so it is deliberately not counted.
        if r.get("content_hash") and r.get("document_id") is not None:
            c.doc_hashes[r["document_id"]] = r["content_hash"]

    distinct_sources = c.supporting_source_count
    if distinct_sources >= 2 and not c.syndicated:
        c.status = INDEPENDENT
    elif c.supporting_document_count >= 2:
        # More than one document, but they are the same source or the same text.
        # Reported as multi_source precisely so it is NOT mistaken for
        # independent confirmation.
        c.status = MULTI
    else:
        c.status = SINGLE
    return c


def group_by_key(rows: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        key = r.get("statement_key") or ""
        if key:
            groups.setdefault(key, []).append(r)
    return groups


def assess_all(rows: list[dict]) -> list[Corroboration]:
    out = [assess(g) for g in group_by_key(rows).values()]
    # Strongest support first: that ordering is the finding.
    return sorted(out, key=lambda c: (c.supporting_source_count,
                                      c.supporting_document_count), reverse=True)


# ---------------------------------------------------------------------------
# Contradiction detection
# ---------------------------------------------------------------------------

@dataclass
class Contradiction:
    finding_a_id: int
    finding_b_id: int
    kind: str          # numeric_mismatch | date_mismatch
    detail: str
    detection_method: str = "deterministic"

    def as_dict(self) -> dict:
        return {"finding_a_id": self.finding_a_id, "finding_b_id": self.finding_b_id,
                "kind": self.kind, "detail": self.detail,
                "detection_method": self.detection_method}


def _numeric_conflict(a: list[float], b: list[float]) -> tuple[float, float] | None:
    """Two figure sets conflict when NEITHER shares a value with the other.

    Requiring total disjointness is deliberate. A claim mentioning several
    numbers ("36,006 crore across 12 districts") overlaps a restatement on at
    least one of them; only when nothing matches is it a genuine disagreement
    rather than a difference of emphasis.
    """
    if not a or not b:
        return None
    for x in a:
        for y in b:
            if x == y:
                return None
            bigger = max(abs(x), abs(y)) or 1.0
            if abs(x - y) / bigger <= NUMERIC_TOLERANCE:
                return None
    return a[0], b[0]


# Kinds of contradiction. `self_contradiction` is separated from the
# cross-source kinds on purpose: one document disagreeing with itself is an
# EXTRACTION artefact and one source disagreeing with another is a FACT about
# the sources, and those call for completely different responses. The previous
# version skipped same-document pairs entirely, which meant extraction
# artefacts were never surfaced at all.
NUMERIC_MISMATCH = "numeric_mismatch"
SELF_NUMERIC = "self_numeric_mismatch"

# DIVERGENCE, NOT MISMATCH, AND THE WORD MATTERS.
#
# Two findings about the same body carrying different event dates are not
# necessarily in conflict: "the UGC issued a notice in 1953" and "the UGC issued
# a notice in 2024" are both true, and the live data produced exactly that pair.
# What the code can establish deterministically is "same subject, different
# date" -- which is a CANDIDATE for review, not a proven disagreement.
#
# Calling it `date_mismatch` would assert a contradiction the evidence does not
# support. Establishing that two claims date the SAME EVENT needs event
# identity, which this project does not have, so the honest move is to name the
# limit rather than let the label overclaim.
DATE_DIVERGENCE = "date_divergence"
SELF_DATE_DIVERGENCE = "self_date_divergence"

# Kept as aliases so older stored rows and tests stay readable.
DATE_MISMATCH = DATE_DIVERGENCE
SELF_DATE = SELF_DATE_DIVERGENCE


def candidate_pairs(rows: list[dict]):
    """Yield pairs of findings that are about the same thing.

    THIS IS THE FIX. The previous version grouped by `statement_key` and only
    compared within a group — but a contradiction is by definition two claims
    whose statements DIFFER, so they always normalise to different keys, land in
    different groups, and were never compared. Contradiction detection could
    therefore only ever find near-verbatim disagreements, which is almost never
    where a real contradiction lives.

    Demonstrated on live data: one document contained both "launched in 2015"
    and "launched in 2019" about the same policy, and `detect()` returned
    nothing.

    Grouping is now by **shared canonical entity and the same finding type**.
    `entities.name_key` already folds aliases, acronyms and jurisdictions, so
    two claims about "UGC" and "University Grants Commission" are recognised as
    being about the same body — with no similarity threshold anywhere, because a
    threshold would silently decide which contradictions get found.

    Requiring the same `finding_type` as well stops a funding figure being
    compared against an enrolment statistic merely because both mention the
    same ministry.
    """
    buckets: dict[tuple, list[dict]] = {}
    for r in rows:
        ftype = r.get("finding_type") or ""
        keys = r.get("entity_keys") or []
        if keys:
            for key in keys:
                buckets.setdefault((key, ftype), []).append(r)
        else:
            # FALLBACK, and it matters. A caller passing rows without entity
            # keys (`all_finding_rows`, or a test fixture) would otherwise land
            # in no bucket at all and have nothing compared -- which is exactly
            # the silent-nothing failure this function was rewritten to fix,
            # reintroduced for a different reason.
            #
            # Falling back to the statement key restores the previous narrow
            # behaviour for those callers: less capable, never silent.
            buckets.setdefault((r.get("statement_key") or "", ftype),
                               []).append(r)

    seen: set[tuple[int, int]] = set()
    for group in buckets.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                ia, ib = a.get("finding_id"), b.get("finding_id")
                if ia is None or ib is None or ia == ib:
                    continue
                # Two claims can share several entities; compare each pair once.
                pair = (min(ia, ib), max(ia, ib))
                if pair in seen:
                    continue
                seen.add(pair)
                yield a, b


def detect(rows: list[dict]) -> list[Contradiction]:
    """Find incompatible claims among findings about the same subject.

    Nothing is resolved. Both findings stay. The output of this function is the
    ability to say "these disagree", never a decision about which is right.

    THE TWO COMPARISONS ARE GROUPED DIFFERENTLY, AND THAT IS THE POINT.

    **Dates** are compared across the wide net (shared entity + finding type).
    `event_date` is a typed field with exactly one meaning per finding — the
    date the thing happened — so two findings about the same policy carrying
    different event dates genuinely disagree, however differently their
    statements are worded. This is what catches the real case found in live
    data: one source saying a policy launched in 2015 and another saying 2019.

    **Numbers** are compared only within a statement group (near-identical
    wording). A first attempt at this fix compared numbers across the wide net
    too, and produced immediate nonsense: "10 key areas" against "NEP 2020"
    read as `10 vs 2020`, and a percentage against a rupee figure read as
    `2.5 vs 2.79e+07`. Two numbers only contradict each other if they measure
    the SAME QUANTITY, and sharing an entity does not establish that — whereas
    near-identical wording does, which is why the original narrow grouping was
    sound for numbers even though it was useless for dates.

    So the fix is not "widen the net"; it is "widen it for the comparison that
    survives widening, and leave the other one alone".

    Same-document disagreements are reported under their own kinds rather than
    skipped, because an extraction artefact is worth seeing.
    """
    found: list[Contradiction] = []
    seen: set[tuple[int, int]] = set()

    # --- dates: wide net, typed field --------------------------------------
    for a, b in candidate_pairs(rows):
        da, db = a.get("event_date"), b.get("event_date")
        if not (da and db) or str(da) == str(db):
            continue
        pair = (min(a["finding_id"], b["finding_id"]),
                max(a["finding_id"], b["finding_id"]))
        if pair in seen:
            continue
        seen.add(pair)
        same_doc = a.get("document_id") == b.get("document_id")
        found.append(Contradiction(
            a["finding_id"], b["finding_id"],
            SELF_DATE_DIVERGENCE if same_doc else DATE_DIVERGENCE,
            f"{da} vs {db}"
            + (" (same document - likely an extraction artefact)" if same_doc
               else " (same subject, different dates - may be two separate "
                    "events rather than a disagreement; needs review)")))

    # --- numbers: narrow net, near-identical wording only ------------------
    for group in group_by_key(rows).values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                pair = (min(a["finding_id"], b["finding_id"]),
                        max(a["finding_id"], b["finding_id"]))
                if pair in seen:
                    continue
                clash = _numeric_conflict(numbers_in(a.get("statement", "")),
                                          numbers_in(b.get("statement", "")))
                if not clash:
                    continue
                seen.add(pair)
                same_doc = a.get("document_id") == b.get("document_id")
                found.append(Contradiction(
                    a["finding_id"], b["finding_id"],
                    SELF_NUMERIC if same_doc else NUMERIC_MISMATCH,
                    f"{clash[0]:g} vs {clash[1]:g}"
                    + (" (same document - likely an extraction artefact)"
                       if same_doc else "")))
    return found
