"""Schema for ContractBreaker's journal: every request of a ContractRun, in order (roadmap S2.1).

The new columns are null in runs stored before it.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("contract_run", sa.Column("dropped", sa.Integer))
    op.add_column("contract_run", sa.Column("journal_truncated", sa.Boolean))
    op.add_column("contract_violation", sa.Column("failed_at", sa.Integer))
    op.create_table(
        "contract_run_request",
        sa.Column("contract_run_id", sa.Uuid, sa.ForeignKey("contract_run.id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False, autoincrement=False),
        sa.Column("sent_by", sa.Text, nullable=False),
        sa.Column("method", sa.Text, nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("headers", JSONB, nullable=False),
        sa.Column("body", sa.LargeBinary),
        sa.Column("status_code", sa.Integer),
        sa.Column("response_sha256", sa.Text),
        sa.PrimaryKeyConstraint("contract_run_id", "position"),
        sa.CheckConstraint(
            "sent_by IN ('engine', 'own_check')", name="ck_contract_run_request_sent_by"
        ),
    )
    op.execute(
        "CREATE TRIGGER contract_run_request_immutable BEFORE UPDATE OR DELETE"
        " ON contract_run_request FOR EACH ROW EXECUTE FUNCTION forbid_mutation()"
    )
    op.execute(
        "CREATE TRIGGER contract_run_request_no_truncate BEFORE TRUNCATE"
        " ON contract_run_request FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
    )


def downgrade() -> None:
    # Drops every stored journal, the dropped counts and the failures' positions: back up first.
    op.drop_table("contract_run_request")
    op.drop_column("contract_violation", "failed_at")
    op.drop_column("contract_run", "journal_truncated")
    op.drop_column("contract_run", "dropped")
