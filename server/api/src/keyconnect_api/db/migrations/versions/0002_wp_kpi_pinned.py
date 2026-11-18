"""WP-kpi: request_events.pinned (sticky hit rate denominator). Expand only.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("request_events", sa.Column("pinned", sa.Boolean(), server_default=sa.text("false"), nullable=True))


def downgrade() -> None:
    op.drop_column("request_events", "pinned")
