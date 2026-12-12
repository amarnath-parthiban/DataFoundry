"""Pipeline Autopsy's Verdicts on Suspects: a person's accept or reject of one Suspect of one
Investigation, append-only (ticket 217). A Verdict never changes the Investigation.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "suspect_verdict",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("investigation_id", sa.Uuid(), nullable=False),
        sa.Column("namespace", sa.Text(), nullable=False),
        sa.Column("node", sa.Text(), nullable=False),
        sa.Column("failure_class", sa.Text(), nullable=True),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.Text(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('accept', 'reject')", name="ck_suspect_verdict_decision"),
        sa.ForeignKeyConstraint(["investigation_id"], ["investigation.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_suspect_verdict_investigation_id", "suspect_verdict", ["investigation_id"])
    op.create_index(
        "ix_suspect_verdict_subject", "suspect_verdict", ["namespace", "node", "failure_class"]
    )
    # Rule 10, ADR 0003: forbid_mutation() is from 0001.
    op.execute(
        "CREATE TRIGGER suspect_verdict_immutable BEFORE UPDATE OR DELETE ON suspect_verdict "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation()"
    )
    op.execute(
        "CREATE TRIGGER suspect_verdict_no_truncate BEFORE TRUNCATE ON suspect_verdict "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
    )


def downgrade() -> None:
    # Dropping the table drops its triggers and every Verdict on a Suspect.
    op.drop_index("ix_suspect_verdict_subject", table_name="suspect_verdict")
    op.drop_index("ix_suspect_verdict_investigation_id", table_name="suspect_verdict")
    op.drop_table("suspect_verdict")
