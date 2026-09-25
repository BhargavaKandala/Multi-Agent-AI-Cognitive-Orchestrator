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


def detect(rows: list[dict]) -> list[Contradiction]:
    """Find incompatible claims among findings that describe the same thing.

    Only compares findings in the same statement group AND from different
    documents: one document disagreeing with itself is an extraction artefact,
    not a source conflict.

    Nothing is resolved. Both findings stay. The output of this function is the
    ability to say "sources disagree", never a decision about which is right.
    """
    found: list[Contradiction] = []
    for group in group_by_key(rows).values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a.get("document_id") == b.get("document_id"):
                    continue

                clash = _numeric_conflict(numbers_in(a.get("statement", "")),
                                          numbers_in(b.get("statement", "")))
                if clash:
                    found.append(Contradiction(
                        a["finding_id"], b["finding_id"], "numeric_mismatch",
                        f"{clash[0]:g} vs {clash[1]:g}"))
                    continue

                da, db = a.get("event_date"), b.get("event_date")
                if da and db and str(da) != str(db):
                    found.append(Contradiction(
                        a["finding_id"], b["finding_id"], "date_mismatch",
                        f"{da} vs {db}"))
    return found
