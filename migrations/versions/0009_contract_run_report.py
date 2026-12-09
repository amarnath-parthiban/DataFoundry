"""A ContractRun's regression test and CI report (ticket 303): Schemathesis's pytest file and
junit report, the credential blanked and response bodies kept (ticket 309's one exception).

A new table, immutable like 0007's: the same `forbid_mutation()` triggers. No stored row
changes; runs stored before this revision have no reports.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contract_run_report",
        sa.Column("contract_run_id", sa.Uuid(), sa.ForeignKey("contract_run.id"), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("contract_run_id", "format"),
        sa.CheckConstraint("format IN ('junit', 'pytest')", name="ck_contract_run_report_format"),
    )
    op.execute(
        "CREATE TRIGGER contract_run_report_immutable BEFORE UPDATE OR DELETE "
        "ON contract_run_report FOR EACH ROW EXECUTE FUNCTION forbid_mutation()"
    )
    op.execute(
        "CREATE TRIGGER contract_run_report_no_truncate BEFORE TRUNCATE "
        "ON contract_run_report FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
    )


def downgrade() -> None:
    # Dropping the table drops its triggers and every stored report: back them up first.
    op.drop_table("contract_run_report")
