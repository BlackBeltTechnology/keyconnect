"""group-admins-and-admin-plugin D18: providers shared with all groups.

A shared provider is an API-key account with no owner and no group: `accounts.shared_all` marks it, and the CHECK
from 0013d now allows owner, group or shared. `shared_caps` holds the realm admin's caps per group id (percent of the
weekly budget; a group not in it gets the default `"*"` entry, else an even split) and `key_end` the key's last 4
characters, the only part the plugin shows ("Shared provider keys stay secret"). Expand only: other accounts are
unchanged. The downgrade refuses while a shared provider exists (disconnect them first, or restore the backup).

Revision ID: 0021e
Revises: 0020
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0021e"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("shared_all", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("accounts", sa.Column("shared_caps", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))
    op.add_column("accounts", sa.Column("key_end", sa.String(length=4), nullable=True))
    op.drop_constraint(op.f("ck_accounts_owner_or_group"), "accounts", type_="check")
    op.create_check_constraint(
        op.f("ck_accounts_owner_or_group"),
        "accounts",
        "owner_id IS NOT NULL OR group_id IS NOT NULL OR shared_all",
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM accounts WHERE shared_all) THEN "
        "RAISE EXCEPTION 'shared providers exist: disconnect them or restore the backup'; END IF; END $$"
    )
    op.drop_constraint(op.f("ck_accounts_owner_or_group"), "accounts", type_="check")
    op.create_check_constraint(
        op.f("ck_accounts_owner_or_group"), "accounts", "owner_id IS NOT NULL OR group_id IS NOT NULL"
    )
    op.drop_column("accounts", "key_end")
    op.drop_column("accounts", "shared_caps")
    op.drop_column("accounts", "shared_all")
