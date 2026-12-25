"""Pipeline Autopsy's RecoveryPlans: unchecked advice read from one Investigation's top Suspect,
append-only (ticket 214, issue #75). A plan never changes the Investigation.

Revision ID: 0016
Revises: 0014
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0014"  # 0015 is issue #185's; point this at it if that one merges first
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recovery_plan",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("investigation_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("rules_version", sa.Text(), nullable=False),
        sa.Column("node", sa.Text(), nullable=True),
        sa.Column("failure_class", sa.Text(), nullable=True),
        sa.Column("steps", postgresql.JSONB(), nullable=False),
        sa.Column("no_plan_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["investigation_id"], ["investigation.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_recovery_plan_investigation_id", "recovery_plan", ["investigation_id"])
    # Rule 10, ADR 0003: forbid_mutation() is from 0001.
    op.execute(
        "CREATE TRIGGER recovery_plan_immutable BEFORE UPDATE OR DELETE ON recovery_plan "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation()"
    )
    op.execute(
        "CREATE TRIGGER recovery_plan_no_truncate BEFORE TRUNCATE ON recovery_plan "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
    )


def downgrade() -> None:
    # Dropping the table drops its triggers and every RecoveryPlan.
    op.drop_index("ix_recovery_plan_investigation_id", table_name="recovery_plan")
    op.drop_table("recovery_plan")
