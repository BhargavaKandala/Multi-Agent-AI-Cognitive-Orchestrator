"""Public datasets via data.gov.in.

What gets ingested is the dataset's CATALOGUE ENTRY — title, description,
publishing ministry, update frequency — not the data rows. That is the right
granularity for this sprint: the platform needs to know a dataset on district
enrolment exists and who publishes it. Loading the rows is a statistics problem,
not a retrieval one, and belongs with the trend visualisations in Sprint 8.

Requires DATA_GOV_IN_API_KEY (free registration). Without it the connector
reports itself unavailable rather than silently contributing nothing.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Iterable

import domain
from . import base

CATALOG_URL = "https://api.data.gov.in/catalog"


class DataGovInConnector:
    name = "data.gov.in"
    doc_type = "dataset"
    authority_tier = 2

    def __init__(self, spec: domain.SourceSpec | None = None):
        self.spec = spec or domain.source_by_name("data.gov.in")
        self.api_key = os.getenv("DATA_GOV_IN_API_KEY", "").strip()

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def fetch(self, since: date | None = None,
              limit: int = 20) -> Iterable[base.RawDocument]:
        if not self.available:
            return
        for term in domain.SEARCH_TERMS[:3]:     # catalogue search is coarse
            url = (f"{CATALOG_URL}?api-key={self.api_key}&format=json"
                   f"&filters[title]={term}&limit={min(limit, 10)}")
            resp = base.get(url, check_robots=False)
            if resp is None:
                continue
            try:
                records = resp.json().get("records", [])
            except ValueError:
                continue
            for rec in records:
                doc = self._to_document(rec)
                if doc is not None:
                    yield doc

    def _to_document(self, rec: dict) -> base.RawDocument | None:
        title = (rec.get("title") or "").strip()
        desc = (rec.get("desc") or rec.get("description") or "").strip()
        if not title:
            return None
        org = rec.get("org") or rec.get("ministry") or ""
        if isinstance(org, list):
            org = " / ".join(str(o) for o in org)

        # Composed body: a catalogue entry has no prose, so state plainly what
        # this record is. A downstream reader must not mistake it for a report.
        content = (
            f"[Dataset catalogue entry] {title}\n\n"
            f"Publisher: {org}\n"
            f"Description: {desc or 'none provided'}\n"
            f"Update frequency: {rec.get('updated_frequency') or 'unspecified'}\n"
            f"Sector: {rec.get('sector') or 'unspecified'}"
        )
        url = rec.get("external_ws_url") or rec.get("source") or ""
        if not url:
            return None
        raw_date = str(rec.get("updated") or rec.get("created") or "")
        return base.RawDocument(
            url=url, title=title, content=content,
            source_name=self.name, doc_type=self.doc_type,
            published_at=raw_date, published_date=base.parse_date(raw_date),
            publisher=str(org) or "data.gov.in",
            licence=self.spec.licence if self.spec else None,
            extra={"catalogue_id": rec.get("index_name")},
        )


def connectors() -> list[DataGovInConnector]:
    conn = DataGovInConnector()
    return [conn] if conn.available else []
