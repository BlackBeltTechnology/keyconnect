"""0006 (keyconnect-owns-membership D1/D8): the 0.4.0 Keycloak mirror becomes KeyConnect's own membership records.

A populated 0005 schema is upgraded in place: ids and seat order kept, disabled -> suspended, a user in several
groups without a home group gets none (named in the report), then downgraded back to the 0.4.0 shape. Constraint
tests: one home group per user, group admin only of the home group, a deleted group's name is reusable.
"""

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


def _seed_040(engine) -> None:
    groups = [
        ("g-platform", "platform", "/platform", None),
        ("g-data", "data", "/data", None),
        ("g-infra", "infra", "/platform/infra", "g-platform"),
        ("g-infra2", "infra", "/data/infra", "g-data"),  # same last segment: renamed "infra (2)"
        ("g-gone", "old", "/old", None),
    ]
    for gid, name, path, parent in groups:
        sql = "insert into groups (id, name, path, parent_id) values (:i, :n, :p, :pa)"
        _ex(engine, sql, i=gid, n=name, p=path, pa=parent)
    _ex(engine, "update groups set deleted_at = now(), litellm_team_id = 'team-old' where id = 'g-gone'")
    _ex(engine, "update groups set litellm_team_id = 'team-platform' where id = 'g-platform'")
    users = [
        # id, state, group, admin, granted, enabled
        ("ana", "one", "g-platform", False, None, True),
        ("ben", "one", "g-platform", True, "2026-01-02T00:00:00Z", True),
        ("cleo", "one", "g-data", True, "2026-01-01T00:00:00Z", True),
        ("dan", "none", None, True, None, True),  # admin, no grant time: migration time, after ben and cleo
        ("bob", "one", "g-data", False, None, False),  # disabled leaver
        ("priya", "many", None, False, None, True),  # two groups, no home attribute
        ("ivo", "one", "g-infra", False, None, True),  # subgroup home
    ]
    for uid, state, gid, admin, granted, enabled in users:
        _ex(
            engine,
            "insert into users (id, username, email, display_name, group_state, group_id, is_admin, admin_granted_at,"
            " enabled, disabled_at, notification_prefs) values (:i, :i, :e, :d, :s, :g, :a,"
            " cast(:t as timestamptz), :en, case when :en then null else now() end, '{}')",
            i=uid,
            e=f"{uid}@example.com",
            d=uid.title(),
            s=state,
            g=gid,
            a=admin,
            t=granted,
            en=enabled,
        )
    members = [
        ("ana", "g-platform"),
        ("ana", "g-data"),  # home platform, ask-only data
        ("ben", "g-platform"),
        ("cleo", "g-data"),
        ("bob", "g-data"),
        ("priya", "g-platform"),
        ("priya", "g-data"),
        ("ivo", "g-infra"),
    ]
    for uid, gid in members:
        _ex(engine, "insert into memberships (user_id, group_id) values (:u, :g)", u=uid, g=gid)
    _ex(
        engine,
        "insert into group_sharing_rules (group_id, rules, raw, valid) values"
        " ('g-platform', '{\"defaultLimit\": 30}', 'x{', false)",
    )
    _ex(
        engine,
        "insert into api_keys (id, user_id, group_id, name, prefix, token_hash, status)"
        " values (:i, 'ana', 'g-platform', 'k', 'sk-kc-x', 'h1', 'active')",
        i=uuid.uuid4(),
    )


def _upgraded(url: str, capsys=None):
    command.upgrade(migrate.config(url), "0005")
    engine = sa.create_engine(sync_url(url))
    _seed_040(engine)
    migrate.upgrade_head(url)
    return engine


def test_0006_turns_the_mirror_into_the_source(url, capsys):
    engine = _upgraded(url)
    with engine.connect() as c:
        status = dict(c.execute(sa.text("select id, status from users")).all())
        assert status == {
            "ana": "active",
            "ben": "active",
            "cleo": "active",
            "dan": "active",
            "bob": "suspended",
            "priya": "active",
            "ivo": "active",
        }
        assert c.scalar(sa.text("select suspended_at is not null from users where id = 'bob'"))
        kinds = {(u, g): k for u, g, k in c.execute(sa.text("select user_id, group_id, kind from memberships"))}
        assert kinds == {
            ("ana", "g-platform"): "home",
            ("ana", "g-data"): "ask_only",
            ("ben", "g-platform"): "home",
            ("cleo", "g-data"): "home",
            ("bob", "g-data"): "home",
            ("priya", "g-platform"): "ask_only",
            ("priya", "g-data"): "ask_only",
            ("ivo", "g-infra"): "home",
        }
        roles = c.execute(
            sa.text("select user_id, role, group_id, granted_by from roles order by granted_at, user_id")
        ).all()
        assert [tuple(r) for r in roles] == [
            ("cleo", "keyconnect-admin", None, "migration"),
            ("ben", "keyconnect-admin", None, "migration"),
            ("dan", "keyconnect-admin", None, "migration"),
        ]
        names = dict(c.execute(sa.text("select id, name from groups")).all())
        assert names["g-infra"] == "infra" and names["g-infra2"] == "infra (2)" and names["g-platform"] == "platform"
        assert c.scalar(sa.text("select litellm_team_id from groups where id = 'g-platform'")) == "team-platform"
        assert c.scalar(sa.text("select rules->>'defaultLimit' from group_sharing_rules")) == "30"
        assert c.scalar(sa.text("select group_id from api_keys")) == "g-platform"
        cols = {col["name"] for col in sa.inspect(c).get_columns("users")}
        assert not cols & {"group_state", "group_id", "is_admin", "admin_granted_at", "enabled", "disabled_at"}
        gcols = {col["name"] for col in sa.inspect(c).get_columns("groups")}
        assert not gcols & {"path", "parent_id"}
    report = capsys.readouterr().out + capsys.readouterr().err
    assert "priya" in report and "without a home group" in report
    assert "bob" in report and "suspended" in report
    assert "g-platform" in report and "invalid" in report
    assert "infra (2)" in report
    engine.dispose()


def test_0006_down_restores_the_040_shape(url):
    engine = _upgraded(url)
    command.downgrade(migrate.config(url), "0005")
    with engine.connect() as c:
        rows = {
            r[0]: tuple(r[1:])
            for r in c.execute(sa.text("select id, group_state, group_id, is_admin, enabled from users"))
        }
        assert rows["ana"] == ("one", "g-platform", False, True)
        assert rows["priya"] == ("many", None, False, True)
        assert rows["bob"] == ("one", "g-data", False, False)
        assert rows["ben"][2] and rows["dan"] == ("none", None, True, True)
        order = c.execute(sa.text("select id from users where is_admin order by admin_granted_at, id")).scalars().all()
        assert order == ["cleo", "ben", "dan"]
        assert c.scalar(sa.text("select path from groups where id = 'g-data'")) == "/data"
        assert c.scalar(sa.text("select count(*) from memberships")) == 8
    migrate.upgrade_head(url)  # and up again
    engine.dispose()


def _head(url):
    migrate.upgrade_head(url)
    engine = sa.create_engine(sync_url(url))
    for gid, name in (("g1", "platform"), ("g2", "data")):
        _ex(engine, "insert into groups (id, name) values (:i, :n)", i=gid, n=name)
    _ex(engine, "insert into users (id, username, display_name, notification_prefs) values ('ana', 'ana', 'Ana', '{}')")
    _ex(engine, "insert into memberships (user_id, group_id, kind) values ('ana', 'g1', 'home')")
    return engine


def test_second_home_group_refused(url):
    engine = _head(url)
    with pytest.raises(sa.exc.IntegrityError):
        _ex(engine, "insert into memberships (user_id, group_id, kind) values ('ana', 'g2', 'home')")
    _ex(engine, "insert into memberships (user_id, group_id, kind) values ('ana', 'g2', 'ask_only')")
    engine.dispose()


ROLE = "insert into roles (user_id, role, group_id, granted_by) values ('ana', :r, :g, 't')"


def test_group_admin_only_of_the_home_group(url):
    engine = _head(url)
    with pytest.raises(sa.exc.DBAPIError, match="home group"):
        _ex(engine, ROLE, r="keyconnect-group-admin", g="g2")
    _ex(engine, ROLE, r="keyconnect-group-admin", g="g1")
    with pytest.raises(sa.exc.DBAPIError, match="home group"):  # moving the home group without ending the role
        _ex(engine, "update memberships set group_id = 'g2' where user_id = 'ana' and kind = 'home'")
    with pytest.raises(sa.exc.DBAPIError):  # the realm admin role has no group
        _ex(engine, ROLE, r="keyconnect-admin", g="g1")
    engine.dispose()


def test_deleted_group_name_reusable(url):
    engine = _head(url)
    with pytest.raises(sa.exc.IntegrityError):
        _ex(engine, "insert into groups (id, name) values ('g3', 'Data')")  # case-insensitive among live groups
    _ex(engine, "update groups set deleted_at = now() where id = 'g2'")
    _ex(engine, "insert into groups (id, name) values ('g3', 'data')")
    engine.dispose()
