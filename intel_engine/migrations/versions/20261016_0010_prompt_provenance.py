"""prompt provenance on findings

Revision ID: 0010
Revises: 0009
Create Date: 2026-10-16

WHY THIS EXISTS

`findings` already records the model (`extraction_model`), the method
(`extraction_method`), the run and the timestamp — all 351 claims carry them.
What it did NOT record is WHICH PROMPT produced the claim, and the prompt
changed during development.

Concretely: the extraction prompt's instructions about locations were rewritten
after it was found that the model filled `country: India` and stopped. Claims
extracted before that rewrite and after it differ in quality, and nothing in
the database distinguishes them. "Re-extract everything older than the prompt
change" was not an answerable query.

A CONTENT HASH RATHER THAN A VERSION NUMBER, deliberately. A manual
`prompt_version = 3` has to be remembered, and the one time it is forgotten the
column becomes actively misleading — worse than absent, because it asserts
sameness that is not there. A hash of the template text cannot be forgotten: it
changes when the prompt changes, by construction.

Nullable, because the 351 existing claims genuinely do not have this
information. Backfilling them with today's hash would be a lie about when they
were made.
"""
from alembic import op
import sqlalchemy as sa

# Bare numeric ids, matching 0001-0009. The descriptive form in the
# docstring header is for humans; alembic needs the id the chain uses.
revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "findings",
        sa.Column("prompt_fingerprint", sa.String(16), nullable=True,
                  comment="sha256 prefix of the extraction prompt template "
                          "that produced this claim. NULL means the claim "
                          "predates prompt tracking, which is a fact about "
                          "the claim, not a gap to be backfilled."),
    )
    # Queried whenever the prompt changes: "which claims predate the current
    # template, and therefore need re-extracting?"
    op.create_index("ix_findings_prompt_fingerprint", "findings",
                    ["prompt_fingerprint"])


def downgrade() -> None:
    op.drop_index("ix_findings_prompt_fingerprint", table_name="findings")
    op.drop_column("findings", "prompt_fingerprint")
