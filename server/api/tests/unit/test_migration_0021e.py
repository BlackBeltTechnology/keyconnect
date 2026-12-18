"""0021e (group-admins-and-admin-plugin D18): providers shared with all groups. `accounts.shared_all` marks an
API-key account with no owner and no group that every group may use after its own accounts and spare tokens;
`shared_caps` holds the realm admin's per-group caps (percent of the weekly budget, absent = an even split). Expand
only; the downgrade refuses while a shared account exists."""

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


def _account(engine, owner: str | None, group: str | None, shared: bool | None = None) -> uuid.UUID:
    aid = uuid.uuid4()
    cols = (
        "id, owner_id, group_id, provider_id, provider_version, family, plan, label, provider_account_id, status,"
        " admin_disabled, admin_removed, models, sharing_enabled, leftovers_enabled"
    )
    vals = ":id, :o, :g, 'deepseek', 1, 'deepseek', 'metered', 'Company key', :pa, 'active', false, false, '[]',"
    vals += " false, false"
    if shared is not None:
        cols, vals = f"{cols}, shared_all", f"{vals}, :s"
    _ex(engine, f"insert into accounts ({cols}) values ({vals})", id=aid, o=owner, g=group, pa=aid.hex, s=shared)
    return aid


@pytest.mark.parametrize("populated", [False, True])
def test_up_and_down(url, populated):
    cfg = migrate.config(url)
    command.upgrade(cfg, "0020")
    engine = sa.create_engine(sync_url(url))
    if populated:
        _ex(engine, "insert into groups (id, name) values ('g-platform', 'platform')")
        _ex(
            engine,
            "insert into users (id, username, display_name, status, notification_prefs)"
            " values ('ana', 'ana', 'Ana Kovacs', 'active', '{}')",
        )
        personal = _account(engine, "ana", "g-platform")
    command.upgrade(cfg, "0021e")
    if populated:
        row = _ex(engine, "select shared_all, shared_caps from accounts where id = :i", i=personal).one()
        assert tuple(row) == (False, {})
        shared = _account(engine, None, None, shared=True)
        with pytest.raises(sa.exc.IntegrityError):  # neither owner, group nor shared with all
            _account(engine, None, None, shared=False)
        with pytest.raises(sa.exc.DBAPIError, match="shared providers"):
            command.downgrade(cfg, "0020")
        _ex(engine, "delete from accounts where id = :i", i=shared)
    command.downgrade(cfg, "0020")
    with engine.connect() as c:
        cols = {col["name"] for col in sa.inspect(c).get_columns("accounts")}
    assert "shared_all" not in cols and "shared_caps" not in cols
    command.upgrade(cfg, "0021e")
    engine.dispose()
