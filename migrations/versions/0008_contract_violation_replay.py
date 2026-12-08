"""A Violation's replay file: the engine's crash file, scrubbed, for `contract replay`.

One nullable text column, not JSONB: the file is opaque to ContractBreaker and must come back
byte for byte. Adding a column changes no stored row, so the immutability triggers from
0007 stay as they are; Violations stored before this revision cannot be replayed.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "contract_violation",
        sa.Column("engine_replay", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    # Dropping the column loses every stored replay file: back them up first.
    op.drop_column("contract_violation", "engine_replay")
