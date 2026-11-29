"""Verdicts: a person's accept or reject on a claim, append-only (ticket 010).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "verdict",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), nullable=False),
        sa.Column("subject_key", sa.Text(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.Text(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('accept', 'reject')", name="ck_verdict_decision"),
        sa.ForeignKeyConstraint(["claim_id"], ["claim.id"]),
        sa.ForeignKeyConstraint(["run_id"], ["analysis_run.id"]),
        sa.ForeignKeyConstraint(["data_source_id"], ["data_source.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_verdict_claim_id", "verdict", ["claim_id"])
    op.create_index("ix_verdict_source_subject_key", "verdict", ["data_source_id", "subject_key"])
    # Rule 10, ADR 0003: append-only like the claims it judges. forbid_mutation() is from 0001.
    op.execute(
        "CREATE TRIGGER verdict_immutable BEFORE UPDATE OR DELETE ON verdict "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation()"
    )
    op.execute(
        "CREATE TRIGGER verdict_no_truncate BEFORE TRUNCATE ON verdict "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
    )


def downgrade() -> None:
    # Dropping the table drops its triggers. Recorded Verdicts are lost: back them up first.
    op.drop_index("ix_verdict_source_subject_key", table_name="verdict")
    op.drop_index("ix_verdict_claim_id", table_name="verdict")
    op.drop_table("verdict")
