"""Sprint 1 — initial PostgreSQL schema + PostGIS

Creates the six Sprint-1 tables and enables PostGIS. Geographic and entity
tables arrive in Sprint 3; PostGIS is enabled now so the extension is in place
before anything depends on it, and so a missing extension fails here (loudly, at
migration time) rather than three sprints later.

Revision ID: 0001
Revises:
Create Date: 2026-09-16
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # PostGIS ships with the postgis/postgis image; CREATE EXTENSION is still
    # required per-database. IF NOT EXISTS keeps the migration idempotent.
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "sources",
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=True),
        sa.Column("doc_type", sa.Text(), nullable=False),
        sa.Column("authority_tier", sa.Integer(), server_default="5", nullable=False),
        sa.Column("licence", sa.Text(), nullable=True),
        sa.Column("crawl_policy", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("source_id", name="pk_sources"),
        sa.UniqueConstraint("name", name="uq_sources_name"),
    )

    op.create_table(
        "documents",
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("doc_uid", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("publisher", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("doc_type", sa.Text(), nullable=True),
        sa.Column("published_at", sa.Text(), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("image_url", sa.Text(), nullable=True),
        sa.Column("first_query", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["source_id"], ["sources.source_id"],
                                name="fk_documents_source_id_sources"),
        sa.PrimaryKeyConstraint("document_id", name="pk_documents"),
        sa.UniqueConstraint("doc_uid", name="uq_documents_doc_uid"),
    )
    op.create_index("ix_documents_retrieved_at", "documents", ["retrieved_at"])
    op.create_index("ix_documents_doc_type", "documents", ["doc_type"])

    op.create_table(
        "chunks",
        sa.Column("chunk_id", sa.BigInteger(), nullable=False),
        sa.Column("chunk_uid", sa.String(length=40), nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.document_id"],
                                name="fk_chunks_document_id_documents",
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("chunk_id", name="pk_chunks"),
        sa.UniqueConstraint("chunk_uid", name="uq_chunks_chunk_uid"),
        sa.UniqueConstraint("document_id", "ordinal",
                            name="uq_chunks_document_ordinal"),
    )

    op.create_table(
        "runs",
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("query", sa.Text(), nullable=True),
        sa.Column("task_type", sa.Text(), server_default="adhoc_query",
                  nullable=False),
        sa.Column("status", sa.Text(), server_default="running", nullable=False),
        sa.Column("source_count", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("elapsed_s", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.PrimaryKeyConstraint("run_id", name="pk_runs"),
    )
    op.create_index("ix_runs_started_at", "runs", ["started_at"])

    op.create_table(
        "findings",
        sa.Column("finding_id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("notes", JSONB(), nullable=True),
        sa.Column("brief", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.run_id"],
                                name="fk_findings_run_id_runs", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.document_id"],
                                name="fk_findings_document_id_documents",
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("finding_id", name="pk_findings"),
    )
    op.create_index("ix_findings_run_id", "findings", ["run_id"])
    op.create_index("ix_findings_document_id", "findings", ["document_id"])

    op.create_table(
        "briefs",
        sa.Column("brief_id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("revisions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.run_id"],
                                name="fk_briefs_run_id_runs", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("brief_id", name="pk_briefs"),
    )
    op.create_index("ix_briefs_run_id", "briefs", ["run_id"])


def downgrade() -> None:
    # Reverse creation order so foreign keys drop cleanly.
    op.drop_table("briefs")
    op.drop_table("findings")
    op.drop_table("runs")
    op.drop_table("chunks")
    op.drop_table("documents")
    op.drop_table("sources")
    # PostGIS is deliberately NOT dropped: other databases or schemas may rely
    # on it, and dropping an extension is not this migration's business.
