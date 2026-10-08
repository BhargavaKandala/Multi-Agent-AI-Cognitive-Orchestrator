"""Sprint 7 — stored evaluations

Purely additive: one new table. Nothing is renamed, dropped or rewritten.

WHY A TABLE RATHER THAN ANOTHER JSONB COLUMN ON `runs`

`runs.metrics` and `runs.agent_trace` are JSONB because their shape is still
moving. A score is different: it is the thing the whole sprint exists to plot
over time, which means it gets queried by column (`WHERE composite < 0.5`,
`AVG(sourcing) GROUP BY week`). Those queries want real numeric columns, and a
run can be scored more than once as revisions happen, so it is one-to-many.

WHY THE WEIGHTS ARE STORED WITH EACH SCORE

The composite is a weighted mean of four sub-scores. If those weights are ever
changed, every composite computed under the old weights becomes incomparable to
every new one — and nothing would say so. Storing the weights that produced each
row means a historical score stays interpretable, and a weight change becomes a
visible event in the data rather than a silent discontinuity in a chart. This is
the same reason `chunks.embedding_model` is stored beside each vector.

The sub-scores are stored individually and not just the composite. A single
number hides which part failed, and which part failed is exactly what the
revision routing needs in order to send work back to the right agent.

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-02
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluations",
        sa.Column("evaluation_id", sa.BigInteger, primary_key=True),
        sa.Column("run_id", sa.String(32),
                  sa.ForeignKey("runs.run_id", ondelete="CASCADE"),
                  nullable=False),
        # The four components, each queryable on its own.
        sa.Column("citation_validity", sa.Numeric(5, 4)),
        sa.Column("sourcing", sa.Numeric(5, 4)),
        sa.Column("coverage", sa.Numeric(5, 4)),
        sa.Column("evidence_depth", sa.Numeric(5, 4)),
        sa.Column("composite", sa.Numeric(5, 4)),
        # What the weights were when this composite was computed.
        sa.Column("weights", JSONB),
        # `passed` is "no defect anything could be done about" — NOT a score
        # threshold. A thin corpus produces a low score that is not the run's
        # fault, and failing it for that would blame the pipeline for a data gap.
        sa.Column("passed", sa.Boolean),
        sa.Column("revisions", sa.Integer, nullable=False, server_default="0"),
        sa.Column("defects", JSONB),
        sa.Column("scored_s", sa.Numeric(10, 6)),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_evaluations_run", "evaluations", ["run_id"])
    op.create_index("ix_evaluations_created", "evaluations", ["created_at"])
    op.create_index("ix_evaluations_composite", "evaluations", ["composite"])


def downgrade() -> None:
    op.drop_index("ix_evaluations_composite", table_name="evaluations")
    op.drop_index("ix_evaluations_created", table_name="evaluations")
    op.drop_index("ix_evaluations_run", table_name="evaluations")
    op.drop_table("evaluations")
