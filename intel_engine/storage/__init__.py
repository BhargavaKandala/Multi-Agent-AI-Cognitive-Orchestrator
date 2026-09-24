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
    content_hash_exists,
    corpus_stats,
    doc_id_for,
    finish_run,
    ingest_document,
    ingestion_activity,
    list_documents,
    list_sources,
    recent_documents,
    recent_findings,
    save_brief,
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
    "finish_run", "save_brief",
    # new in Sprint 2 — the ingestion path
    "upsert_source", "source_ids", "ingest_document", "content_hash_exists",
    "corpus_stats",
    # read models for the dashboard
    "list_documents", "list_sources", "recent_findings", "ingestion_activity",
    # infrastructure
    "engine", "dispose", "healthcheck", "explain_db_error", "DATABASE_URL",
]
