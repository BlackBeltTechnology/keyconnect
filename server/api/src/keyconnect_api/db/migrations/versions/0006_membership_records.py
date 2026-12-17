"""keyconnect-owns-membership D1/D8: the 0.4.0 Keycloak mirror becomes KeyConnect's own membership records.

In place, no Keycloak read: ids are kept (LiteLLM teams, keys, accounts and audit rows still match).
- `users.status` active|suspended from `enabled` (0.4.0 leavers stay blocked), `disabled_at` -> `suspended_at`.
- `memberships.kind` home|ask_only: home from `users.group_id` (state "one"), every other row ask-only; one home per
  user (partial unique index). A user in several groups without a home group gets none.
- `roles` from `users.is_admin` with `granted_at = admin_granted_at` (NULL: migration time, after the dated ones, ties
  by user id: the 0.4.0 seat order). `keyconnect-group-admin` must name the holder's home group (deferred constraint
  triggers on both tables, so a write may set both in one transaction).
- `groups`: `path`/`parent_id` dropped (subgroups stay their own groups, named by their last segment); names unique
  among live groups, case-insensitive (duplicates get " (2)", " (3)" in creation order and are reported).
- `membership_effects_pending`: effects that failed after a committed change, retried by reconcile (D2).
The replaced columns are dropped after the copy (rollback = restore the pre-upgrade backup). A report goes to the
`migrate` log: people without a home group, groups with invalid rules, disabled users now suspended, renamed groups.

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADMIN, GROUP_ADMIN = "keyconnect-admin", "keyconnect-group-admin"

_TRIGGER = f"""
CREATE FUNCTION kc_group_admin_home() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM roles r
    WHERE r.role = '{GROUP_ADMIN}'
      AND (TG_TABLE_NAME <> 'roles' OR r.user_id = NEW.user_id)
      AND (TG_TABLE_NAME <> 'memberships' OR r.user_id IN (
            CASE WHEN TG_OP = 'DELETE' THEN OLD.user_id ELSE NEW.user_id END,
            CASE WHEN TG_OP = 'INSERT' THEN NEW.user_id ELSE OLD.user_id END))
      AND NOT EXISTS (
        SELECT 1 FROM memberships m WHERE m.user_id = r.user_id AND m.group_id = r.group_id AND m.kind = 'home')
  ) THEN
    RAISE EXCEPTION 'keyconnect-group-admin must be of the holder''s home group';
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER trg_roles_group_admin_home AFTER INSERT OR UPDATE ON roles
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION kc_group_admin_home();
CREATE CONSTRAINT TRIGGER trg_memberships_group_admin_home AFTER INSERT OR UPDATE OR DELETE ON memberships
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION kc_group_admin_home();
"""


def _report(conn: sa.Connection) -> None:
    def names(sql: str) -> list[str]:
        return [str(r[0]) for r in conn.execute(sa.text(sql))]

    lines = ["keyconnect-owns-membership import report (0006):"]
    homeless = names(
        "SELECT u.id || ' (' || coalesce(u.email, u.username) || ')' FROM users u WHERE EXISTS"
        " (SELECT 1 FROM memberships m WHERE m.user_id = u.id) AND NOT EXISTS"
        " (SELECT 1 FROM memberships m WHERE m.user_id = u.id AND m.kind = 'home') ORDER BY 1"
    )
    lines.append(f"  people in groups without a home group (they see 'You need an invite'): {homeless or 'none'}")
    invalid = names("SELECT group_id FROM group_sharing_rules WHERE NOT valid ORDER BY 1")
    lines.append(f"  groups with invalid sharing rules (last valid rules kept): {invalid or 'none'}")
    suspended = names(
        "SELECT id || ' (' || coalesce(email, username) || ')' FROM users WHERE status = 'suspended' ORDER BY 1"
    )
    lines.append(f"  disabled users now suspended: {suspended or 'none'}")
    for line in lines:
        print(line, flush=True)


def upgrade() -> None:
    conn = op.get_bind()
    # users: status from enabled
    op.add_column("users", sa.Column("status", sa.String(16), nullable=False, server_default="active"))
    op.alter_column("users", "disabled_at", new_column_name="suspended_at")
    op.execute("UPDATE users SET status = 'suspended', suspended_at = coalesce(suspended_at, now()) WHERE NOT enabled")
    op.execute("UPDATE users SET suspended_at = NULL WHERE enabled")
    # memberships: kind, home from users.group_id
    op.add_column("memberships", sa.Column("kind", sa.String(16), nullable=False, server_default="ask_only"))
    op.execute(
        "INSERT INTO memberships (user_id, group_id) SELECT u.id, u.group_id FROM users u WHERE u.group_state = 'one'"
        " AND u.group_id IS NOT NULL ON CONFLICT DO NOTHING"
    )
    op.execute(
        "UPDATE memberships m SET kind = 'home' FROM users u WHERE u.id = m.user_id AND u.group_state = 'one'"
        " AND u.group_id = m.group_id"
    )
    op.create_index(
        "uq_memberships_home", "memberships", ["user_id"], unique=True, postgresql_where=sa.text("kind = 'home'")
    )
    # roles from is_admin (seat order kept)
    op.create_table(
        "roles",
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("group_id", sa.String(64), sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=True),
        sa.Column("granted_by", sa.String(64), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("user_id", "role", name="pk_roles"),
        sa.CheckConstraint(
            f"(role = '{ADMIN}' AND group_id IS NULL) OR (role = '{GROUP_ADMIN}' AND group_id IS NOT NULL)",
            name="ck_roles_role_group",
        ),
    )
    op.create_index("ix_roles_group_id", "roles", ["group_id"])
    op.execute(
        f"INSERT INTO roles (user_id, role, granted_by, granted_at) SELECT id, '{ADMIN}', 'migration',"
        " coalesce(admin_granted_at, now()) FROM users WHERE is_admin"
    )
    op.execute(_TRIGGER)
    # groups: flat, names unique among live groups
    op.execute(
        "WITH d AS (SELECT id, row_number() OVER (PARTITION BY lower(name) ORDER BY created_at, id) AS n"
        " FROM groups WHERE deleted_at IS NULL)"
        " UPDATE groups g SET name = g.name || ' (' || d.n || ')' FROM d WHERE d.id = g.id AND d.n > 1"
    )
    renamed = (
        conn.execute(
            sa.text(
                "SELECT id || ' -> ' || name FROM groups WHERE deleted_at IS NULL AND name ~ ' \\(\\d+\\)$' ORDER BY 1"
            )
        )
        .scalars()
        .all()
    )
    op.drop_column("groups", "path")
    op.drop_column("groups", "parent_id")
    op.execute("CREATE UNIQUE INDEX uq_groups_live_name ON groups (lower(name)) WHERE deleted_at IS NULL")
    # pending effects (D2)
    op.create_table(
        "membership_effects_pending",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("object_type", sa.String(16), nullable=False),  # user|group
        sa.Column("object_id", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("object_type", "object_id", name="uq_membership_effects_pending_object_type_object_id"),
    )
    _report(conn)
    print(f"  groups renamed to keep names unique: {list(renamed) or 'none'}", flush=True)
    # the replaced columns go after the copy
    op.drop_index("ix_users_group_id", table_name="users")
    for col in ("group_state", "group_id", "is_admin", "admin_granted_at", "enabled"):
        op.drop_column("users", col)


def downgrade() -> None:
    op.add_column("users", sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("users", sa.Column("admin_granted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))
    fk = sa.ForeignKey("groups.id", name="fk_users_group_id_groups")
    op.add_column("users", sa.Column("group_id", sa.String(64), fk, nullable=True))
    op.add_column("users", sa.Column("group_state", sa.String(8), nullable=False, server_default="none"))
    op.create_index("ix_users_group_id", "users", ["group_id"])
    op.execute("UPDATE users SET enabled = (status = 'active')")
    op.execute(
        "UPDATE users u SET is_admin = true, admin_granted_at = r.granted_at FROM roles r"
        f" WHERE r.user_id = u.id AND r.role = '{ADMIN}'"
    )
    op.execute(
        "UPDATE users u SET group_state = 'one', group_id = m.group_id FROM memberships m"
        " WHERE m.user_id = u.id AND m.kind = 'home'"
    )
    op.execute(
        "UPDATE users u SET group_state = 'many' WHERE group_state = 'none'"
        " AND EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = u.id)"
    )
    op.alter_column("users", "suspended_at", new_column_name="disabled_at")
    op.drop_column("users", "status")
    op.drop_table("membership_effects_pending")
    op.execute("DROP INDEX uq_groups_live_name")
    op.add_column("groups", sa.Column("parent_id", sa.String(64), nullable=True))
    op.add_column("groups", sa.Column("path", sa.String(1024), nullable=False, server_default=""))
    op.execute("UPDATE groups SET path = '/' || name")
    op.alter_column("groups", "path", server_default=None)
    op.execute("DROP TRIGGER trg_memberships_group_admin_home ON memberships")
    op.execute("DROP TRIGGER trg_roles_group_admin_home ON roles")
    op.execute("DROP FUNCTION kc_group_admin_home()")
    op.drop_table("roles")
    op.drop_index("uq_memberships_home", table_name="memberships")
    op.drop_column("memberships", "kind")
