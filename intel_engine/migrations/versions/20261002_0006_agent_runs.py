"""Sprint 6 — persist multi-agent runs and their traces

Purely additive: two nullable columns on `runs`. Nothing is renamed or dropped
and no existing row is rewritten.

WHY THIS EXISTS

The multi-agent pipeline produces a full trace — every agent, its model, its
duration, whether it failed. Returning that in the HTTP response and keeping
nothing is precisely the defect fixed in migration 0004, where per-run metrics
were computed and discarded, making "is this improving?" unanswerable in
principle. Agent-level timing is the substrate Sprint 7's evaluation loop needs;
discarding it would mean rebuilding it later from nothing.

  * `parent_run_id` — self-referential. A multi-agent run decomposes into
    sub-questions, and a future sprint may record each as its own run. SET NULL
    rather than CASCADE so deleting a parent never silently erases the
    measurement history of its children.

  * `agent_trace` (JSONB) — the trace as returned. JSONB for the same reason
    `runs.metrics` is: the shape is still moving, and a run predating a field
    lacks the key rather than reporting a misleading zero.

`task_type` already exists from migration 0001 and needs no change; multi-agent
runs record `task_type='multi_agent'` so they can be told apart from the
single-question runs that share the table.

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-02
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("parent_run_id", sa.String(32), nullable=True))
    op.create_foreign_key("fk_runs_parent", "runs", "runs",
                          ["parent_run_id"], ["run_id"], ondelete="SET NULL")
    op.create_index("ix_runs_parent", "runs", ["parent_run_id"])
    op.add_column("runs", sa.Column("agent_trace", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "agent_trace")
    op.drop_index("ix_runs_parent", table_name="runs")
    op.drop_constraint("fk_runs_parent", "runs", type_="foreignkey")
    op.drop_column("runs", "parent_run_id")
