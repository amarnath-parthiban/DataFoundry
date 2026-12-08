"""ContractBreaker's app state: Contracts, ContractRuns, Violations and their Verdicts, all
immutable (ticket 309).

No response body and no credential is stored. A Violation's replay outcome is written when it
is recorded, so its column is null until replay is built.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("contract", "contract_run", "contract_violation", "contract_verdict")


def upgrade() -> None:
    op.create_table(
        "contract",
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("document", sa.Text(), nullable=False),
        sa.Column("stored_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("sha256"),
    )
    op.create_table(
        "contract_run",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contract_sha256", sa.Text(), nullable=False),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("spec", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("defects", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column("cut_short", sa.Boolean(), nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False),
        sa.Column("elapsed_s", sa.Float(), nullable=False),
        sa.CheckConstraint("target IN ('sample', 'local')", name="ck_contract_run_target"),
        sa.ForeignKeyConstraint(["contract_sha256"], ["contract.sha256"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_contract_run_contract_sha256", "contract_run", ["contract_sha256"])
    op.create_table(
        "contract_violation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contract_run_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("check", sa.Text(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("reproduction", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=True),
        sa.Column("replays_failed", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["contract_run_id"], ["contract_run.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_contract_violation_contract_run_id", "contract_violation", ["contract_run_id"]
    )
    op.create_table(
        "contract_verdict",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contract_violation_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.Text(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('accept', 'reject')", name="ck_contract_verdict_decision"),
        sa.ForeignKeyConstraint(["contract_violation_id"], ["contract_violation.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_contract_verdict_contract_violation_id", "contract_verdict", ["contract_violation_id"]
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
    # Dropping the tables drops their triggers. Every stored ContractRun is lost: back up first.
    op.drop_index("ix_contract_verdict_contract_violation_id", table_name="contract_verdict")
    op.drop_table("contract_verdict")
    op.drop_index("ix_contract_violation_contract_run_id", table_name="contract_violation")
    op.drop_table("contract_violation")
    op.drop_index("ix_contract_run_contract_sha256", table_name="contract_run")
    op.drop_table("contract_run")
    op.drop_table("contract")
