"""group-admins-and-admin-plugin D4, D17: invite links. Expand only.

- `invite_links`: shareable join links (`token_hash` only, never the token), lifetime and use limit; `uses` is
  counted by one atomic UPDATE in the accept transaction. Deleted 30 days after expiry.

Revision ID: 0007a
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007a"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    ts = sa.DateTime(timezone=True)
    op.create_table(
        "invite_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.String(64), sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", ts, nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", ts, nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("uses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("revoked_at", ts, nullable=True),
        sa.Column("revoked_by", sa.String(64), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invite_links")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_invite_links_token_hash")),
    )
    op.create_index(op.f("ix_invite_links_group_id"), "invite_links", ["group_id"])
    op.create_index(op.f("ix_invite_links_expires_at"), "invite_links", ["expires_at"])


def downgrade() -> None:
    op.drop_table("invite_links")
