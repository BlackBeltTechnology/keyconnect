"""group-admins-and-admin-plugin D5: people join only through invite links; sign-up emails are not confirmed.

- `users.email_verified`: Keycloak no longer sends a confirmation mail, so a sign-up's email is shown but proves
  nothing. Emails stored so far were verified ones.
- `invite_links.used_by`: who used a one-person link.
- `group_invites` (email and ask-only invites) existed only in unreleased builds of 0007a: dropped where present.

Revision ID: 0022e
Revises: 0021e
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022e"
down_revision: str | None = "0021e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE users SET email_verified = true WHERE email IS NOT NULL")
    op.add_column("invite_links", sa.Column("used_by", sa.String(length=64), nullable=True))
    op.execute("DROP TABLE IF EXISTS group_invites")


def downgrade() -> None:
    op.drop_column("invite_links", "used_by")
    op.execute("UPDATE users SET email = NULL WHERE NOT email_verified")  # older versions treat every email as verified
    op.drop_column("users", "email_verified")
