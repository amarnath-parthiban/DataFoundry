"""DatasetVersions: a SyntheticDataset's series and parent (ticket 109).

Two nullable columns. Adding a column changes no stored row, so the immutability triggers from
0003 stay as they are, and datasets generated before this revision are in no series.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("synthetic_dataset", sa.Column("series", sa.Text(), nullable=True))
    op.add_column(
        "synthetic_dataset",
        sa.Column("parent_id", sa.Uuid(), sa.ForeignKey("synthetic_dataset.id"), nullable=True),
    )


def downgrade() -> None:
    # Every dataset stays, but which series each was in and its parent are lost.
    op.drop_column("synthetic_dataset", "parent_id")
    op.drop_column("synthetic_dataset", "series")
