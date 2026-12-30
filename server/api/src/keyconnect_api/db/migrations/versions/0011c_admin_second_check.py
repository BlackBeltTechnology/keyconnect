"""Admins' second check once per period (group-admins-and-admin-plugin D19 revised, task 8.3). Expand only.

`users.second_check_at`: when this realm admin last passed a level-2 (`acr` 2: passkey, or password plus code) gate
sign-in, on KeyConnect's clock. The gate asks Keycloak for level 2 only when it is older than
`KEYCONNECT_ADMIN_CHECK_DAYS`; NULL = never recorded (the next gate sign-in asks for it).

Revision ID: 0011c
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011c"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("second_check_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "second_check_at")
