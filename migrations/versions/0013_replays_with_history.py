"""ContractBreaker's replays from a clean start with the run's history (roadmap S2.2).

Null in Violations stored before it, and in those that reproduced alone.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("contract_violation", sa.Column("replays_failed_with_history", sa.Integer))


def downgrade() -> None:
    # Drops the outcomes of those replays; they can be made again from the journal.
    op.drop_column("contract_violation", "replays_failed_with_history")
