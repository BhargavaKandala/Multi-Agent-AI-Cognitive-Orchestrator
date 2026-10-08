"""Sprint 8 — read-only analytics for the dashboard.

Every number is a SQL aggregate over stored rows, so each chart can be checked
against the query behind it. No model is involved, and no value is computed in
Python that could have been computed in SQL — that keeps the two from drifting.

Counts always travel with proportions. "60% government sources" over five
documents is true and useless, and shipping the denominator is the only defence.
"""
from .queries import (authority_mix, composition_by_type,  # noqa: F401
                      documents_over_time, domain_overview, entity_graph,
                      geography, ingestion_over_time, quality_over_time,
                      source_explorer, thin_documents)

__all__ = ["domain_overview", "authority_mix", "composition_by_type",
           "documents_over_time", "ingestion_over_time", "quality_over_time",
           "geography", "source_explorer", "thin_documents", "entity_graph"]
