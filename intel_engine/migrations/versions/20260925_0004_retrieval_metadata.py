"""Sprint 3 (addendum) — retrieval metadata and run metrics

Two additions, both purely additive: no table is renamed, no column is dropped,
no existing row is rewritten. Unlike 0003 this one is safe to autogenerate; it
is written out by hand anyway so the reasoning travels with the schema.

  1. runs.metrics (JSONB)
     The pipeline already computed a full metric record every run — retrieved,
     gate_kept, screened, analysed, skipped, per-stage seconds,
     findings_extracted, entities_created, reasoning_calls_avoided — and then
     discarded it when the response was sent. It lived in memory only. That
     made "is the system improving?" unanswerable in principle: nothing was
     kept to compare one run against another.

     JSONB rather than 20 columns, because the metric set is still moving. A run
     predating a metric simply lacks the key, which honestly represents "not
     measured then" — distinct from a stored zero, which would claim it was
     measured and found to be none.

  2. retrievals
     One row per (run, candidate). `documents` records what a document IS; it
     records almost nothing about how it was OBTAINED, and retrieval facts are
     per-run rather than per-document — the same URL fetched in two runs has two
     ranks, two gate scores, two outcomes.

     Crucially this also records the candidates that were REJECTED. They are the
     more informative half: gate precision over time cannot be measured if what
     the gate discarded is never written down. document_id is nullable for
     exactly that reason — a dropped candidate is never enriched or upserted, so
     it has no document row, and url/title/source_name live on the retrieval so
     it is still fully described.

Existing rows are unaffected: `runs.metrics` is NULL for every historical run,
which correctly reads as "this run predates measurement" rather than as zeroes.

Revision ID: 0004
Revises: 0003
Create Date: 2026-09-25
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("metrics", JSONB, nullable=True))

    op.create_table(
        "retrievals",
        sa.Column("retrieval_id", sa.BigInteger, primary_key=True),
        sa.Column("run_id", sa.String(32),
                  sa.ForeignKey("runs.run_id", ondelete="CASCADE"),
                  nullable=False),
        # NULLABLE: a candidate that was scored and dropped is never enriched
        # into a document. SET NULL rather than CASCADE so that pruning the
        # document corpus never silently erases the measurement history.
        sa.Column("document_id", sa.BigInteger,
                  sa.ForeignKey("documents.document_id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("rank", sa.Integer),
        sa.Column("url", sa.Text),
        sa.Column("title", sa.Text),
        sa.Column("source_name", sa.Text),
        sa.Column("query", sa.Text),
        sa.Column("search_terms", sa.Text),
        sa.Column("gate_score", sa.Numeric(6, 3)),
        sa.Column("gate_status", sa.Text),
        sa.Column("gate_matched", JSONB),
        sa.Column("content_chars", sa.Integer),
        sa.Column("outcome", sa.Text),
        sa.Column("retrieved_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_retrievals_run", "retrievals", ["run_id"])
    op.create_index("ix_retrievals_document", "retrievals", ["document_id"])
    op.create_index("ix_retrievals_status", "retrievals", ["gate_status"])
    op.create_index("ix_retrievals_retrieved_at", "retrievals", ["retrieved_at"])


def downgrade() -> None:
    op.drop_index("ix_retrievals_retrieved_at", table_name="retrievals")
    op.drop_index("ix_retrievals_status", table_name="retrievals")
    op.drop_index("ix_retrievals_document", table_name="retrievals")
    op.drop_index("ix_retrievals_run", table_name="retrievals")
    op.drop_table("retrievals")
    op.drop_column("runs", "metrics")
