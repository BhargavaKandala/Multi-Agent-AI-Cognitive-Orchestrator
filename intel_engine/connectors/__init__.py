"""Connectors — one module per upstream, all behind a single interface.

    fetch(since: date | None, limit: int) -> Iterable[RawDocument]

`active_connectors()` returns only those that can actually contribute right now:
a connector needing a key or a seed list it does not have excludes itself, rather
than appearing in the sweep and ingesting zero documents every time.
"""

from .base import Connector, RawDocument, extract_text, looks_like_prose, parse_date

__all__ = [
    "Connector", "RawDocument", "extract_text", "looks_like_prose", "parse_date",
    "active_connectors", "all_connector_specs",
]


def active_connectors() -> list[Connector]:
    """Every connector that is configured and able to fetch."""
    from . import datasets, gov_portal, gov_report_pdf, news, research_papers

    found: list[Connector] = []
    # Ordered most-authoritative first. Ingestion order does not affect storage,
    # but it makes a sweep's log read top-down by source quality.
    for module in (gov_portal, gov_report_pdf, research_papers, datasets, news):
        try:
            found.extend(module.connectors())
        except Exception:
            # A connector that cannot even construct itself is skipped, not fatal.
            continue
    return found


def all_connector_specs() -> list[dict]:
    """Declared capability, regardless of whether it is usable — for diagnostics."""
    import domain
    return [
        {"name": s.name, "doc_type": s.doc_type,
         "authority_tier": s.authority_tier, "licence": s.licence,
         "base_url": s.base_url, "crawl_policy": s.crawl_policy,
         "feeds": len(s.feeds)}
        for s in domain.ALL_SOURCES
    ]
