"""Sprint 4 — chunk embeddings

Purely additive: three nullable columns on `chunks`, which is empty, so no row
is rewritten and nothing existing can break.

WHY THE VECTOR LIVES IN POSTGRES

ChromaDB was the stated plan and is still viable — measured, it installs and
works under Smart App Control (persistent client, add and query all fine on
1.5.9). It was deferred on evidence rather than preference: adopting it now adds
51 packages, ten of them compiled (onnxruntime, grpcio, tokenizers, numpy,
bcrypt, mmh3, pybase64 …), and BUMPS nineteen already installed — including
pydantic, pydantic_core, uvicorn and anyio, which are the FastAPI stack this
service runs on. On a machine where Smart App Control has already revoked a
compiled dependency mid-sprint (lxml, after it had imported cleanly the same
day), that is a large surface to take on for a 41-document corpus.

`chunks.chunk_uid` was designed from Sprint 1 as "the key ChromaDB will share,
so Chroma can be deleted and rebuilt from Postgres alone". Keeping the
authoritative vector here is exactly that design, not a departure from it:
Chroma becomes a rebuildable index, adoptable when corpus size makes approximate
search necessary. At this size brute-force cosine is milliseconds, so an ANN
index would solve a problem this dataset does not have.

`embedding_model` and `embedding_dim` are stored because vectors from different
models are NOT comparable. Mixing them silently would poison every similarity
score computed across them, with no error to notice.

Revision ID: 0005
Revises: 0004
Create Date: 2026-09-25
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("chunks", sa.Column("embedding", JSONB, nullable=True))
    op.add_column("chunks", sa.Column("embedding_model", sa.Text, nullable=True))
    op.add_column("chunks", sa.Column("embedding_dim", sa.Integer, nullable=True))


def downgrade() -> None:
    op.drop_column("chunks", "embedding_dim")
    op.drop_column("chunks", "embedding_model")
    op.drop_column("chunks", "embedding")
