"""A production flag on a DataSource: no module opens a source that has it (issue #185).

Sources registered before it are not production.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "data_source",
        sa.Column("production", sa.Boolean, nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    # Forgets which sources are production: older code reads every registered source.
    op.drop_column("data_source", "production")
