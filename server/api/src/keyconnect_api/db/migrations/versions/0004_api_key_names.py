"""API keys: one listed key per name and user (web client double-submit fix). Expand only.

Keys created twice by the double-submit bug share a name; listed (non-revoked) duplicates per user and
case-insensitive name get " (2)", " (3)", ... in creation order (the oldest keeps its name), then the partial unique
index `uq_api_keys_user_name` (user_id, name) WHERE status <> 'revoked' is created. Revoked keys keep their names
(they are no longer listed; a name can be reused after revoking). Downgrade drops the index; names stay.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE api_keys k SET name = left(k.name, 64 - length(d.sfx)) || d.sfx
        FROM (
            SELECT id, n, ' (' || n || ')' AS sfx FROM (
                SELECT id, row_number() OVER (PARTITION BY user_id, lower(name) ORDER BY created_at, id) AS n
                FROM api_keys WHERE status <> 'revoked'
            ) ranked
        ) d
        WHERE k.id = d.id AND d.n > 1
        """
    )
    op.create_index(
        "uq_api_keys_user_name",
        "api_keys",
        ["user_id", "name"],
        unique=True,
        postgresql_where=sa.text("status <> 'revoked'"),
    )


def downgrade() -> None:
    op.drop_index("uq_api_keys_user_name", table_name="api_keys")
