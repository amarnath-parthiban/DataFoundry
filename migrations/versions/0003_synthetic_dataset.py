"""SyntheticDatasets: Data Mirage's generated copies, immutable (ticket 108).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "synthetic_dataset",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("analysis_run_id", sa.Uuid(), nullable=False),
        sa.Column("data_source", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("data_mirage_version", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_synthetic_dataset_analysis_run_id", "synthetic_dataset", ["analysis_run_id"]
    )
    # Rule 10, ADR 0003: a dataset is never changed. forbid_mutation() is from 0001.
    op.execute(
        "CREATE TRIGGER synthetic_dataset_immutable BEFORE UPDATE OR DELETE ON synthetic_dataset "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation()"
    )
    op.execute(
        "CREATE TRIGGER synthetic_dataset_no_truncate BEFORE TRUNCATE ON synthetic_dataset "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
    )


def downgrade() -> None:
    # Dropping the table drops its triggers. Dataset records are lost; their SQLite files stay.
    op.drop_index("ix_synthetic_dataset_analysis_run_id", table_name="synthetic_dataset")
    op.drop_table("synthetic_dataset")
