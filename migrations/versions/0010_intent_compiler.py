"""Intent Compiler's app state (ticket 410): Intents, compile attempts and their Plans,
Approvals, model calls, PlanRuns and their events, all append-only.

Six new tables with the same `forbid_mutation()` triggers as earlier revisions. No stored row
changes. No row read from a source, no credential and no DuckDB message is ever stored.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = (
    "intent",
    "intent_plan",
    "intent_approval",
    "intent_model_invocation",
    "plan_run",
    "plan_run_event",
)
_JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "intent",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("intent_hash", sa.Text(), nullable=False),
        sa.Column("document", _JSONB, nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("data_source", sa.Text(), nullable=False),
        sa.Column("request", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("origin IN ('file', 'request')", name="ck_intent_origin"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_intent_intent_hash", "intent", ["intent_hash"])
    op.create_table(
        "intent_plan",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("intent_id", sa.Uuid(), nullable=False),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("snapshot_id", sa.Text(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("validation", _JSONB, nullable=False),
        sa.Column("plan", _JSONB, nullable=True),
        sa.Column("plan_hash", sa.Text(), nullable=True),
        sa.Column("approval_needed", sa.Boolean(), nullable=True),
        sa.Column("compiler_version", sa.Text(), nullable=True),
        sa.Column("compiled_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("outcome IN ('planned', 'refused')", name="ck_intent_plan_outcome"),
        sa.ForeignKeyConstraint(["intent_id"], ["intent.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_intent_plan_intent_id", "intent_plan", ["intent_id"])
    op.create_table(
        "intent_approval",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("intent_plan_id", sa.Uuid(), nullable=False),
        sa.Column("plan_hash", sa.Text(), nullable=False),
        sa.Column("approved_by", sa.Text(), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["intent_plan_id"], ["intent_plan.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_intent_approval_intent_plan_id", "intent_approval", ["intent_plan_id"])
    op.create_table(
        "intent_model_invocation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("intent_id", sa.Uuid(), nullable=True),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Integer(), nullable=False),
        sa.Column("temperature", sa.Float(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("answer_tokens", sa.Integer(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("failure_class", sa.Text(), nullable=True),
        sa.Column("reason_class", sa.Text(), nullable=True),
        sa.Column("raw_answer", sa.Text(), nullable=True),
        sa.Column("invoked_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('intent', 'refuse', 'failed')",
            name="ck_intent_model_invocation_outcome",
        ),
        sa.CheckConstraint(
            "length(raw_answer) <= 16384", name="ck_intent_model_invocation_raw_answer_length"
        ),
        sa.ForeignKeyConstraint(["intent_id"], ["intent.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_intent_model_invocation_intent_id", "intent_model_invocation", ["intent_id"]
    )
    op.create_table(
        "plan_run",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("intent_plan_id", sa.Uuid(), nullable=False),
        sa.Column("intent_approval_id", sa.Uuid(), nullable=True),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("failed_step", sa.Text(), nullable=True),
        sa.Column("failure_class", sa.Text(), nullable=True),
        sa.Column("check_rule", sa.Text(), nullable=True),
        sa.Column("check_count", sa.Integer(), nullable=True),
        sa.Column("limits", _JSONB, nullable=False),
        sa.Column("result", _JSONB, nullable=False),
        sa.Column("run_folder", sa.Text(), nullable=False),
        sa.Column("exports", _JSONB, nullable=False),
        sa.CheckConstraint("outcome IN ('completed', 'failed')", name="ck_plan_run_outcome"),
        sa.ForeignKeyConstraint(["intent_approval_id"], ["intent_approval.id"]),
        sa.ForeignKeyConstraint(["intent_plan_id"], ["intent_plan.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plan_run_intent_plan_id", "plan_run", ["intent_plan_id"])
    op.create_table(
        "plan_run_event",
        sa.Column("plan_run_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", _JSONB, nullable=False),
        sa.ForeignKeyConstraint(["plan_run_id"], ["plan_run.id"]),
        sa.PrimaryKeyConstraint("plan_run_id", "position"),
    )
    # Rule 10, ADR 0003: append-only. forbid_mutation() is from 0001.
    for table in _TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_mutation()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
        )


def downgrade() -> None:
    # Dropping the tables drops their triggers and every stored Intent, Plan and PlanRun:
    # back them up first.
    op.drop_table("plan_run_event")
    op.drop_index("ix_plan_run_intent_plan_id", table_name="plan_run")
    op.drop_table("plan_run")
    op.drop_index("ix_intent_model_invocation_intent_id", table_name="intent_model_invocation")
    op.drop_table("intent_model_invocation")
    op.drop_index("ix_intent_approval_intent_plan_id", table_name="intent_approval")
    op.drop_table("intent_approval")
    op.drop_index("ix_intent_plan_intent_id", table_name="intent_plan")
    op.drop_table("intent_plan")
    op.drop_index("ix_intent_intent_hash", table_name="intent")
    op.drop_table("intent")
