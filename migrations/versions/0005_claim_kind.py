"""Claim kinds, the role among them: the claim table accepts only the kinds the code knows
(ticket 016). Role claims fit the existing columns, so no column changes.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_claim_kind", "claim", "kind IN ('key', 'relationship', 'finding', 'role')"
    )


def downgrade() -> None:
    # Stored role claims stay: code before this revision cannot read them, and rule 10 forbids
    # deleting them. Rolling back after any analyze needs a fresh app database (docs/RELEASE.md).
    op.drop_constraint("ck_claim_kind", "claim", type_="check")
