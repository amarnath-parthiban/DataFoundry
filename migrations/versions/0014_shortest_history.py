"""ContractBreaker's shortest history of a Violation that needs one (roadmap S2.3).

Null in Violations stored before it, and in those that need no history or have none found.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("contract_violation", sa.Column("shortest_history", postgresql.JSONB))


def downgrade() -> None:
    # Drops the positions found; the search can be made again from the journal.
    op.drop_column("contract_violation", "shortest_history")
