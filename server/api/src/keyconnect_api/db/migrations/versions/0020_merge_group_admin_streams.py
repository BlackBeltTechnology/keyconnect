"""Joins the migration branches of group-admins-and-admin-plugin (built in parallel streams from 0006): sign-in
checks and device grants (0011c, 0012c), group accounts (0013d), group invites and invite links (0007a). No schema
change.

Revision ID: 0020
Revises: 0007a, 0012c, 0013d
"""

from collections.abc import Sequence

revision: str = "0020"
down_revision: tuple[str, ...] = ("0007a", "0012c", "0013d")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
