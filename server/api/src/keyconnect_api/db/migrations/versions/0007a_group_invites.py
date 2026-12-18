"""group-admins-and-admin-plugin D4, D17: group invites and invite links. Expand only.

- `group_invites`: an ask-only invite of an existing user (`invitee_user_id`) or an email invite with a personal
  join link (`invitee_email`, lower case, `token_hash` = SHA-256 hex of the link token). Status pending, accepted,
  declined, withdrawn (expired = pending past `expires_at`). One pending invite per person (or email) and group.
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
        "group_invites",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("group_id", sa.String(64), sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invitee_user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("invitee_email", sa.String(320), nullable=True),
        sa.Column("inviter_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("token_hash", sa.String(64), nullable=True),
        sa.Column("created_at", ts, nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", ts, nullable=False),
        sa.Column("answered_at", ts, nullable=True),
        sa.CheckConstraint(
            "invitee_user_id IS NOT NULL OR invitee_email IS NOT NULL", name=op.f("ck_group_invites_invitee")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_group_invites")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_group_invites_token_hash")),
    )
    op.create_index(op.f("ix_group_invites_group_id"), "group_invites", ["group_id"])
    op.create_index(op.f("ix_group_invites_invitee_user_id"), "group_invites", ["invitee_user_id"])
    op.create_index(
        "uq_group_invites_pending_user",
        "group_invites",
        ["group_id", "invitee_user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending' AND invitee_user_id IS NOT NULL"),
    )
    op.create_index(
        "uq_group_invites_pending_email",
        "group_invites",
        ["group_id", sa.text("lower(invitee_email)")],
        unique=True,
        postgresql_where=sa.text("status = 'pending' AND invitee_email IS NOT NULL"),
    )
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
    op.drop_table("group_invites")
