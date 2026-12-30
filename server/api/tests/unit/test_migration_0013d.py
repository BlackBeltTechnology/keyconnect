"""0013d (group-admins-and-admin-plugin D24): group accounts. `accounts.owner_id` may be NULL for an account owned by
its group (`group_id` then required), `managed_by` names the admin who connected it. Expand only: personal accounts are
unchanged; the downgrade refuses while a group account exists (disconnect them first, or restore the backup)."""

import uuid

import pytest
import sqlalchemy as sa
from alembic import command
from keyconnect_api.db import migrate, sync_url


@pytest.fixture
def url(pg_db):
    return pg_db(head=False)


def _ex(engine, sql: str, **kw):
    with engine.begin() as c:
        return c.execute(sa.text(sql), kw)


def _account(engine, owner: str | None, group: str | None = "g-platform", managed_by: str | None = None) -> uuid.UUID:
    aid = uuid.uuid4()
    cols = (
        "id, owner_id, group_id, provider_id, provider_version, family, plan, label, provider_account_id, status,"
        " admin_disabled, admin_removed, models, sharing_enabled, leftovers_enabled"
    )
    vals = ":id, :o, :g, 'openai', 1, 'openai', 'metered', 'Team key', :pa, 'active', false, false, '[]', true, false"
    if managed_by is not None:
        cols, vals = f"{cols}, managed_by", f"{vals}, :m"
    _ex(engine, f"insert into accounts ({cols}) values ({vals})", id=aid, o=owner, g=group, pa=aid.hex, m=managed_by)
    return aid


def _seed(engine) -> None:
    _ex(engine, "insert into groups (id, name) values ('g-platform', 'platform')")
    users = "insert into users (id, username, display_name, status, notification_prefs)"
    users += " values (:i, :i, :n, 'active', '{}')"
    _ex(engine, users, i="ana", n="Ana Kovacs")


@pytest.mark.parametrize("populated", [False, True])
def test_up_and_down(url, populated):
    cfg = migrate.config(url)
    command.upgrade(cfg, "0006")
    engine = sa.create_engine(sync_url(url))
    if populated:
        _seed(engine)
        personal = _account(engine, "ana")
    command.upgrade(cfg, "0013d")
    if populated:
        row = _ex(engine, "select owner_id, managed_by from accounts where id = :i", i=personal).one()
        assert tuple(row) == ("ana", None)
        group_acc = _account(engine, None, managed_by="ana")
        with pytest.raises(sa.exc.IntegrityError):  # a group account needs its group
            _account(engine, None, group=None, managed_by="ana")
        with pytest.raises(sa.exc.DBAPIError, match="group accounts"):
            command.downgrade(cfg, "0006")
        _ex(engine, "delete from accounts where id = :i", i=group_acc)
    command.downgrade(cfg, "0006")
    with engine.connect() as c:
        cols = {col["name"]: col for col in sa.inspect(c).get_columns("accounts")}
    assert "managed_by" not in cols and cols["owner_id"]["nullable"] is False
    command.upgrade(cfg, "0013d")
    engine.dispose()
