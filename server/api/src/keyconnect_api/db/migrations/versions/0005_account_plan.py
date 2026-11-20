"""WP-accounts: detected plan and owner fee (subscription-accounts "Plan fee from the detected plan"). Expand only.

`accounts.plan_name`: the plan the provider login reported ("Ultra"); "" read but unknown; NULL not read yet
(existing rows: the accounts runner reads them once, `accounts.plans.backfill_due`). `accounts.fee_by_owner`: the
owner set `subscription_fee_usd`; plan detection never overwrites it. `accounts.provider_email`: the email the
provider login reported, shown to the owner only (account names never use it).

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("plan_name", sa.String(48), nullable=True))
    op.add_column("accounts", sa.Column("fee_by_owner", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("accounts", sa.Column("provider_email", sa.String(320), nullable=True))


def downgrade() -> None:
    op.drop_column("accounts", "provider_email")
    op.drop_column("accounts", "fee_by_owner")
    op.drop_column("accounts", "plan_name")
