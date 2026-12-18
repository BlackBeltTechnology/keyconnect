"""group-admins-and-admin-plugin D24: group accounts managed by admins.

An account owned by its group has no owner: `accounts.owner_id` becomes nullable, a CHECK keeps `group_id` set when
it is NULL, and `managed_by` names the admin who connected it ("Managed by Ana Kovacs"; SET NULL when that user goes).
Expand only: personal accounts are unchanged. The downgrade refuses while a group account exists (disconnect them
first, or restore the pre-upgrade backup).

Revision ID: 0013d
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013d"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("managed_by", sa.String(length=64), nullable=True))
    op.create_foreign_key(
        op.f("fk_accounts_managed_by_users"), "accounts", "users", ["managed_by"], ["id"], ondelete="SET NULL"
    )
    op.alter_column("accounts", "owner_id", existing_type=sa.String(length=64), nullable=True)
    op.create_check_constraint(
        op.f("ck_accounts_owner_or_group"), "accounts", "owner_id IS NOT NULL OR group_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM accounts WHERE owner_id IS NULL) THEN "
        "RAISE EXCEPTION 'group accounts exist: disconnect them or restore the backup'; END IF; END $$"
    )
    op.drop_constraint(op.f("ck_accounts_owner_or_group"), "accounts", type_="check")
    op.alter_column("accounts", "owner_id", existing_type=sa.String(length=64), nullable=False)
    op.drop_constraint(op.f("fk_accounts_managed_by_users"), "accounts", type_="foreignkey")
    op.drop_column("accounts", "managed_by")
