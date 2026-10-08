"""Sprint 9 — dataset versions, and persisting the answer

Purely additive: one new table and one new column.

1. `dataset_versions` — a record of every export: the quality floor that was
   applied, the counts that cleared it, the split, and the content hash. Without
   this, "the dataset" means whatever the exporter last happened to produce, and
   two experiments reporting different numbers could not be told apart from two
   experiments run against different data.

2. `runs.answer` — the final answer text.

   THE SAME DEFECT, FOUND A THIRD TIME. The answer was computed, returned in the
   HTTP response, and discarded. Migration 0004 fixed exactly this for run
   metrics; 0006 fixed it for the agent trace; this fixes it for the answer
   itself. The pattern is consistent enough to be worth naming: anything this
   system produces and does not store cannot later be measured, compared or
   exported, and the cost of discovering that is always paid later than the cost
   of storing it.

   It surfaced here because the dataset exporter needs the answer text to build
   grounded-answer training examples, and there was nothing to read.

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-02
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("answer", sa.Text, nullable=True))
    op.add_column("runs", sa.Column("citations", JSONB, nullable=True))

    op.create_table(
        "dataset_versions",
        sa.Column("dataset_version_id", sa.BigInteger, primary_key=True),
        sa.Column("label", sa.Text, nullable=False),
        # The floor that was applied, stored so the export is reproducible and
        # so a change to the floor is visible in the record rather than being an
        # unexplained change in the counts.
        sa.Column("criteria", JSONB, nullable=False),
        sa.Column("examples_total", sa.Integer, nullable=False,
                  server_default="0"),
        sa.Column("examples_train", sa.Integer, nullable=False,
                  server_default="0"),
        sa.Column("examples_validation", sa.Integer, nullable=False,
                  server_default="0"),
        sa.Column("documents", sa.Integer, nullable=False, server_default="0"),
        sa.Column("candidates", sa.Integer, nullable=False, server_default="0"),
        sa.Column("rejected", JSONB),
        sa.Column("duplicates_removed", sa.Integer, nullable=False,
                  server_default="0"),
        # False when the corpus was too small for a train/validation split to
        # carry meaning. Recorded, because a dataset that cannot be split is a
        # different artefact from one that can.
        sa.Column("split_usable", sa.Boolean, nullable=False,
                  server_default=sa.text("false")),
        sa.Column("split_reasons", JSONB),
        # sha256 over the serialised examples: two exports with the same hash
        # are the same data, whatever their labels say.
        sa.Column("content_hash", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )
    op.create_index("ix_dataset_versions_created", "dataset_versions",
                    ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_dataset_versions_created", table_name="dataset_versions")
    op.drop_table("dataset_versions")
    op.drop_column("runs", "citations")
    op.drop_column("runs", "answer")
