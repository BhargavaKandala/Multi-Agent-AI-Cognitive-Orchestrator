"""Research papers via OpenAlex.

OpenAlex is a free, open catalogue of scholarly works: documented API, no key
required, CC0 metadata. Sending a contact address puts the caller in the "polite
pool", which is both courteous and faster.

Only ABSTRACTS are ingested, never full texts. Abstracts are the part OpenAlex
redistributes; full texts sit behind publisher licences this project has no right
to copy. That is a deliberate limit, not an oversight.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Iterable

import domain
from . import base

OPENALEX_WORKS = "https://api.openalex.org/works"


class OpenAlexConnector:
    name = "OpenAlex"
    doc_type = "paper"
    authority_tier = 3

    def __init__(self, spec: domain.SourceSpec | None = None):
        self.spec = spec or domain.source_by_name("OpenAlex")
        # OpenAlex asks for a contact address; it is sent as a query parameter,
        # which is their documented mechanism.
        self.mailto = os.getenv("OPENALEX_MAILTO", "").strip()

    def fetch(self, since: date | None = None,
              limit: int = 20) -> Iterable[base.RawDocument]:
        per_term = max(1, limit // max(1, len(domain.SEARCH_TERMS)))
        produced = 0
        for term in domain.SEARCH_TERMS:
            if produced >= limit:
                return
            for doc in self._search(term, per_term, since):
                if produced >= limit:
                    return
                produced += 1
                yield doc

    def _search(self, term: str, count: int,
                since: date | None) -> Iterable[base.RawDocument]:
        filters = ["has_abstract:true"]
        if since:
            filters.append(f"from_publication_date:{since.isoformat()}")
        params = {
            "search": term,
            "per-page": str(min(count, 50)),
            "filter": ",".join(filters),
            "sort": "publication_date:desc",
        }
        if self.mailto:
            params["mailto"] = self.mailto
        query = "&".join(f"{k}={v}" for k, v in params.items())
        resp = base.get(f"{OPENALEX_WORKS}?{query}", check_robots=False)
        if resp is None:
            return
        try:
            results = resp.json().get("results", [])
        except ValueError:
            return

        for work in results:
            doc = self._to_document(work)
            if doc is not None:
                yield doc

    def _to_document(self, work: dict) -> base.RawDocument | None:
        title = (work.get("title") or work.get("display_name") or "").strip()
        abstract = _inverted_index_to_text(work.get("abstract_inverted_index"))
        if not title or not abstract:
            return None
        if domain.is_excluded(title):
            return None

        # Prefer a DOI URL (stable) over a landing page.
        doi = work.get("doi") or ""
        url = doi or (work.get("id") or "")
        if not url:
            return None

        raw_date = work.get("publication_date") or ""
        venue = ((work.get("primary_location") or {}).get("source") or {})
        publisher = venue.get("display_name") or "OpenAlex"

        # Authors are useful provenance and become entities in Sprint 3.
        authors = [
            (a.get("author") or {}).get("display_name")
            for a in (work.get("authorships") or [])
        ]
        authors = [a for a in authors if a][:10]

        return base.RawDocument(
            url=url,
            title=title,
            # The abstract IS the document here; label it so no downstream reader
            # mistakes it for a full text.
            content=f"[Abstract] {abstract}",
            source_name="OpenAlex",
            doc_type=self.doc_type,
            published_at=raw_date,
            published_date=base.parse_date(raw_date),
            publisher=publisher,
            licence=self.spec.licence if self.spec else "CC0 metadata",
            extra={"authors": authors, "openalex_id": work.get("id"),
                   "cited_by_count": work.get("cited_by_count")},
        )


def _inverted_index_to_text(index: dict | None) -> str:
    """OpenAlex stores abstracts as {word: [positions]}. Rebuild the prose.

    Deterministic reconstruction, not paraphrase: each word is placed back at its
    recorded position, so the result is the abstract as published.
    """
    if not index:
        return ""
    positions: list[tuple[int, str]] = []
    for word, spots in index.items():
        for spot in spots or []:
            positions.append((spot, word))
    if not positions:
        return ""
    positions.sort()
    return " ".join(word for _pos, word in positions)


def connectors() -> list[OpenAlexConnector]:
    return [OpenAlexConnector(s) for s in domain.RESEARCH_SOURCES]
