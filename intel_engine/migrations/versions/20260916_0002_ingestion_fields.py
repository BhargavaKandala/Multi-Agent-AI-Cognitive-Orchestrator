"""Sprint 2 — ingestion fields: parsed date, per-document licence, dedupe index

Revision ID: 0002
Revises: 0001
Create Date: 2026-09-16
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # The parsed publication date. Nullable on purpose: plenty of upstreams give
    # an unparseable date, and inventing one would be worse than admitting it.
    op.add_column("documents", sa.Column("published_date", sa.Date(), nullable=True))
    # Licence is per-document, not per-source: a news aggregate spans publishers
    # with different terms, and a government portal can mix public releases with
    # third-party material.
    op.add_column("documents", sa.Column("licence", sa.Text(), nullable=True))

    op.create_index("ix_documents_published_date", "documents", ["published_date"])
    # Deliberately a plain index, not UNIQUE: syndicated copies of one release
    # share a content hash, and that is a fact to record rather than reject.
    op.create_index("ix_documents_content_hash", "documents", ["content_hash"])


def downgrade() -> None:
    op.drop_index("ix_documents_content_hash", table_name="documents")
    op.drop_index("ix_documents_published_date", table_name="documents")
    op.drop_column("documents", "licence")
    op.drop_column("documents", "published_date")
