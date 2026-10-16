"""Persistence layer for the research-intelligence platform.

Replaces v1's single-file `store.py` (SQLite) with PostgreSQL + PostGIS behind a
repository API. The package re-exports exactly the surface v1 exposed, so
`import storage as store` is a drop-in substitution for `import store`.

  db.py            connection, pooling, actionable error messages, healthcheck
  models.py        schema (SQLAlchemy Core tables)
  repositories.py  the only module that writes SQL
  migrate_sqlite.py one-time import of a v1 engine.db

Nothing outside this package should import `models` or build its own SQL.
"""

from .db import DATABASE_URL, dispose, engine, explain_db_error, healthcheck
from .repositories import (
    all_finding_rows,
    claim_embedding_stats,
    finding_rows_with_entities,
    findings_needing_embedding,
    findings_with_embeddings,
    save_finding_embedding,
    agent_runs,
    begin_run,
    chunk_stats,
    dataset_versions_list,
    content_hash_exists,
    corpus_stats,
    doc_id_for,
    documents_already_chunked,
    documents_needing_chunks,
    embedded_chunks,
    evaluation_history,
    evaluation_summary,
    finish_agent_run,
    finish_run,
    ingest_document,
    finding_provenance,
    ingestion_activity,
    intelligence_stats,
    list_documents,
    list_entities,
    list_findings,
    list_relationships,
    list_sources,
    recent_documents,
    recent_findings,
    record_retrievals,
    retrieval_rows,
    retrieval_summary,
    run_history,
    run_finding_rows,
    save_brief,
    clear_chunks,
    save_chunks,
    save_dataset_version,
    save_evaluation,
    save_finding,
    source_ids,
    stats,
    upsert_document,
    upsert_source,
)

__all__ = [
    # v1 contract — unchanged signatures and return shapes
    "doc_id_for", "upsert_document", "save_finding", "recent_documents", "stats",
    # new in Sprint 1
    "finish_run", "begin_run", "save_brief",
    # new in Sprint 3 (addendum) — retrieval metadata + retained run metrics
    "record_retrievals", "retrieval_rows", "retrieval_summary", "run_history",
    # new in Sprint 4 — chunking and semantic retrieval
    "save_chunks", "clear_chunks", "documents_needing_chunks",
    "documents_already_chunked", "embedded_chunks", "chunk_stats",
    # new in Sprint 6 — multi-agent runs and their traces
    "finish_agent_run", "agent_runs",
    # new in Sprint 7 - stored evaluations
    "save_evaluation", "evaluation_history", "evaluation_summary",
    # new in Sprint 9 - dataset exports
    "save_dataset_version", "dataset_versions_list",
    "finding_rows_with_entities",
    # semantic corroboration
    "save_finding_embedding", "findings_needing_embedding",
    "findings_with_embeddings", "claim_embedding_stats",
    # new in Sprint 2 — the ingestion path
    "upsert_source", "source_ids", "ingest_document", "content_hash_exists",
    "corpus_stats",
    # read models for the dashboard
    "list_documents", "list_sources", "recent_findings", "ingestion_activity",
    # Sprint 3 — the intelligence layer
    "list_findings", "finding_provenance", "list_entities", "list_relationships",
    "run_finding_rows", "all_finding_rows", "intelligence_stats",
    # infrastructure
    "engine", "dispose", "healthcheck", "explain_db_error", "DATABASE_URL",
]
