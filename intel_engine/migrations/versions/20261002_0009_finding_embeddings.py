"""Semantic corroboration — embeddings on findings

Purely additive: two nullable columns on `findings`.

WHY

Corroboration groups claims by `statement_key`, which requires near-identical
wording. Measured on live data: **120 claims across 25 documents produced ZERO
matches.** Two sources stating the same fact in their own words never group, so
`independently_corroborated` could only ever detect near-verbatim agreement —
which in practice means syndicated copies, not independent confirmation.

That was recorded as a known structural limit rather than patched, because the
obvious patch is dangerous. Grouping on shared entities — the fix applied to
contradiction detection — would assert that two sources confirm each other when
they may be saying different things about the same body. **Inventing
confirmation is far worse here than under-reporting it**, in a project whose
whole claim is that support is counted honestly.

What makes a real fix possible is that the embedding model already exists for
retrieval. Two claims that mean the same thing have similar vectors regardless
of wording, which is exactly the comparison `statement_key` cannot make.

WHY STORE THE VECTOR RATHER THAN EMBED ON DEMAND

Each embedding costs ~2s on this CPU-pinned machine. Corroboration is computed
**on read** by design (a stale corroboration count is worse than none), so
embedding 120+ claims per request is not an option. Storing them also follows
the lesson this project has now learned three times: anything produced and not
stored cannot later be measured or compared.

`embedding_model` travels with the vector for the same reason it does on
`chunks`: vectors from different models are not comparable, and mixing them
silently would poison every similarity score computed across them.

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-02
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("findings", sa.Column("embedding", JSONB, nullable=True))
    op.add_column("findings", sa.Column("embedding_model", sa.Text, nullable=True))


def downgrade() -> None:
    op.drop_column("findings", "embedding_model")
    op.drop_column("findings", "embedding")
