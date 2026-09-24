"""News, via the v1 retrieval pipeline.

DELIBERATE DEVIATION from the Sprint 2 plan, which said `pipeline.py` would
*become* this module. It doesn't, and shouldn't: `pipeline.py` is still the
retrieval library the query-driven engine path uses, and moving it would break
that for no gain. This connector WRAPS it instead, so the aggregator-link
resolution and prose validation that v1 earned the hard way are reused rather
than reimplemented. `pipeline.py` is now a shared library with two callers.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable

import domain
from pipeline import DataPipeline
from . import base


class NewsConnector:
    name = "News aggregate"
    doc_type = "news"
    authority_tier = 4

    def __init__(self, spec: domain.SourceSpec | None = None):
        self.spec = spec or domain.source_by_name("News aggregate")

    def fetch(self, since: date | None = None,
              limit: int = 20) -> Iterable[base.RawDocument]:
        # A fresh pipeline per sweep: its dedup memory is per-instance, and a
        # long-lived one would suppress a story that legitimately reappears.
        pipe = DataPipeline()
        per_term = max(1, limit // max(1, len(domain.SEARCH_TERMS)))

        produced = 0
        for term in domain.SEARCH_TERMS:
            if produced >= limit:
                return
            # enrich=True: full-text resolution and lead-image extraction are
            # exactly what v1's pipeline does well, and the domain sweep wants
            # depth rather than the cheap snippet the relevance gate screens on.
            try:
                articles = pipe.fetch_news([term], page_size=per_term, enrich=True)
            except Exception:
                continue                  # one bad term must not end the sweep
            for art in articles:
                if produced >= limit:
                    return
                doc = self._to_document(art)
                if doc is None:
                    continue
                if since and doc.published_date and doc.published_date < since:
                    continue
                produced += 1
                yield doc

    def _to_document(self, art) -> base.RawDocument | None:
        if not art.url or not art.title:
            return None
        if domain.is_excluded(art.title):
            return None
        return base.RawDocument(
            url=art.url,
            title=art.title,
            content=art.content or "",
            source_name=self.name,
            doc_type=self.doc_type,
            published_at=art.published_at or "",
            published_date=base.parse_date(art.published_at or ""),
            publisher=art.source or "",
            licence=self.spec.licence if self.spec else None,
            image_url=getattr(art, "image_url", None),
        )


def connectors() -> list[NewsConnector]:
    return [NewsConnector(s) for s in domain.NEWS_SOURCES]
