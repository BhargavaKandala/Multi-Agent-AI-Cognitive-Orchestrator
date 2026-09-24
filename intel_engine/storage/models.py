"""Schema definition — SQLAlchemy Core tables.

Core rather than the ORM on purpose: this layer is queried analytically (GROUP BY
over regions, recursive relationship walks) far more than it is navigated
object-by-object, and Core keeps the generated SQL something you can read and
tune. It is also what Alembic autogenerate works best against.

SPRINT 1 SCOPE. Six tables: `sources`, `documents`, `chunks`, `runs`, `findings`,
`briefs`. Geographic and entity tables (`regions`, `entities`, `policies`,
`relations`, and their link tables) arrive in Sprint 3 — see
docs/ARCHITECTURE_EVOLUTION.md. They are deliberately absent here rather than
stubbed, so the migration history reflects when each concept actually became real.

`chunks` and `briefs` ARE created now but stay empty until Sprints 4 and 5. They
are provisioned early because their keys are what `findings` and the vector store
will join against, and settling those keys once is cheaper than migrating the
foreign keys later.
"""

from sqlalchemy import (
    BigInteger, Column, Date, DateTime, ForeignKey, Index, Integer, MetaData,
    Numeric, String, Table, Text, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB

# Explicit naming convention so Alembic generates stable, predictable constraint
# names instead of database-assigned ones — without this, autogenerate produces
# spurious diffs on every run.
metadata = MetaData(naming_convention={
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
})


# --- sources ---------------------------------------------------------------
# The connector registry. `authority_tier` is the field that makes evidence
# weighting possible later (Sprint 5): a government gazette and a blog post are
# both "documents", and the retriever must be able to tell them apart.
sources = Table(
    "sources", metadata,
    Column("source_id", Integer, primary_key=True),
    Column("name", Text, nullable=False, unique=True),
    Column("base_url", Text),
    Column("doc_type", Text, nullable=False),
    # 1 = primary government/legal, 2 = government report, 3 = peer-reviewed,
    # 4 = established news, 5 = other web. Lower is more authoritative.
    Column("authority_tier", Integer, nullable=False, server_default="5"),
    Column("licence", Text),
    Column("crawl_policy", Text),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
)


# --- documents -------------------------------------------------------------
# One row per unique retrieved item.
#
# `doc_uid` is v1's doc_id — a sha1(url|title)[:16]. It is preserved verbatim so
# provenance keys already written into v1's findings, and any brief that cites
# them, keep resolving after the migration. The internal BIGSERIAL `document_id`
# is what foreign keys use, because a 16-char hash is a poor join key.
documents = Table(
    "documents", metadata,
    Column("document_id", BigInteger, primary_key=True),
    Column("doc_uid", String(32), nullable=False, unique=True),
    Column("source_id", Integer, ForeignKey("sources.source_id"), nullable=True),
    Column("publisher", Text),          # as reported by the feed ("Reuters")
    Column("url", Text),
    Column("title", Text),
    Column("doc_type", Text),           # news | gov_page | gov_report | paper | dataset
    Column("published_at", Text),       # verbatim, as the upstream reported it
    # Sprint 2: the parsed form. Both are kept — the string for fidelity (upstream
    # formats are wildly inconsistent and some are unparseable), the date so that
    # "documents from the last 12 months" is answerable at all. v1 stored only the
    # string, which made every time-based question impossible.
    Column("published_date", Date),
    Column("licence", Text),            # per-document: one source can mix licences
    Column("retrieved_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Column("content", Text),
    Column("content_hash", String(64)),  # sha256 of content, for change detection
    Column("image_url", Text),           # lead image the vision layer reads
    Column("first_query", Text),         # the query that first surfaced this document
    Index("ix_documents_retrieved_at", "retrieved_at"),
    Index("ix_documents_doc_type", "doc_type"),
    Index("ix_documents_published_date", "published_date"),
    # Content-level dedupe: the same release syndicated to three outlets has
    # three URLs and one hash. Not UNIQUE — two documents legitimately sharing a
    # hash is information the ingester records, not an error it rejects.
    Index("ix_documents_content_hash", "content_hash"),
)


# --- chunks ----------------------------------------------------------------
# Provisioned in Sprint 1, populated in Sprint 4. `chunk_uid` is the key shared
# with ChromaDB: the vector store holds embeddings keyed by this value, and every
# citation a model produces points at one. That shared key is what lets Chroma be
# deleted and rebuilt from Postgres alone.
chunks = Table(
    "chunks", metadata,
    Column("chunk_id", BigInteger, primary_key=True),
    Column("chunk_uid", String(40), nullable=False, unique=True),
    Column("document_id", BigInteger,
           ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False),
    Column("ordinal", Integer, nullable=False),     # position within the document
    Column("char_start", Integer),
    Column("char_end", Integer),
    Column("token_count", Integer),
    Column("text", Text, nullable=False),
    Column("embedded_at", DateTime(timezone=True)),  # NULL = not yet in the vector store
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    UniqueConstraint("document_id", "ordinal", name="uq_chunks_document_ordinal"),
)


# --- runs ------------------------------------------------------------------
# v1 never persisted runs — `findings.run_id` was a bare string pointing at
# nothing, so a completed run's history vanished when the process exited. Giving
# runs a real table is what makes quality-over-time (Sprint 7) plottable at all.
runs = Table(
    "runs", metadata,
    Column("run_id", String(32), primary_key=True),   # v1's 12-char hex id
    Column("query", Text),
    Column("task_type", Text, nullable=False, server_default="adhoc_query"),
    Column("status", Text, nullable=False, server_default="running"),
    Column("source_count", Integer),
    Column("started_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Column("finished_at", DateTime(timezone=True)),
    Column("elapsed_s", Numeric(10, 2)),
    Index("ix_runs_started_at", "started_at"),
)


# --- findings --------------------------------------------------------------
# One row per (run, document): the structured notes plus the per-source brief.
# `notes` becomes JSONB rather than v1's TEXT-encoded JSON, so the accumulated
# research is queryable — "every finding mentioning this institution" is now a
# database question instead of a full scan and parse in Python.
findings = Table(
    "findings", metadata,
    Column("finding_id", BigInteger, primary_key=True),
    Column("run_id", String(32), ForeignKey("runs.run_id", ondelete="CASCADE"),
           nullable=False),
    Column("document_id", BigInteger,
           ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False),
    Column("notes", JSONB),
    Column("brief", Text),
    Column("model", Text),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Index("ix_findings_run_id", "run_id"),
    Index("ix_findings_document_id", "document_id"),
)


# --- briefs ----------------------------------------------------------------
# The run-level consolidated synthesis (v1's cross-source brief). Provisioned
# now, written from Sprint 5 when citations become chunk-addressable.
briefs = Table(
    "briefs", metadata,
    Column("brief_id", BigInteger, primary_key=True),
    Column("run_id", String(32), ForeignKey("runs.run_id", ondelete="CASCADE"),
           nullable=False),
    Column("text", Text, nullable=False),
    Column("revisions", Integer, nullable=False, server_default="0"),
    Column("model", Text),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
    Index("ix_briefs_run_id", "run_id"),
)
