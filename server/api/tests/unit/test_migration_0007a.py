"""0007a (group-admins-and-admin-plugin D4, D17): `group_invites` and `invite_links`, expand only.

Up and down on an empty and on a populated 0006 database; the populated rows survive both ways. Constraints: an
invite names a user or an email, one pending invite per person and group, token hashes are unique.
"""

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


def _tables(engine) -> set[str]:
    return set(sa.inspect(engine).get_table_names())


def _seed(engine) -> None:
    _ex(engine, "insert into groups (id, name) values ('g-design', 'design')")
    _ex(
        engine,
        "insert into users (id, username, email, display_name, notification_prefs)"
        " values ('u-kenji', 'kenji', 'kenji@example.com', 'Kenji', '{}'),"
        " ('u-ana', 'ana', 'ana@example.com', 'Ana', '{}')",
    )
    _ex(engine, "insert into memberships (user_id, group_id, kind) values ('u-kenji', 'g-design', 'home')")


@pytest.mark.parametrize("populated", [False, True])
def test_0007a_up_and_down(url, populated):
    engine = sa.create_engine(sync_url(url))
    command.upgrade(migrate.config(url), "0006")
    if populated:
        _seed(engine)
    assert not {"group_invites", "invite_links"} & _tables(engine)
    migrate.upgrade_head(url)
    assert {"group_invites", "invite_links"} <= _tables(engine)
    if populated:
        _ex(
            engine,
            "insert into group_invites (id, group_id, invitee_user_id, inviter_id, status, expires_at)"
            " values (gen_random_uuid(), 'g-design', 'u-ana', 'u-kenji', 'pending', now() + interval '7 days')",
        )
        _ex(
            engine,
            "insert into invite_links (id, group_id, token_hash, created_by, expires_at, max_uses)"
            " values (gen_random_uuid(), 'g-design', repeat('a', 64), 'u-kenji', now() + interval '7 days', 10)",
        )
    command.downgrade(migrate.config(url), "0006")
    assert not {"group_invites", "invite_links"} & _tables(engine)
    if populated:
        assert _ex(engine, "select count(*) from memberships").scalar() == 1
    migrate.upgrade_head(url)  # and up again
    assert {"group_invites", "invite_links"} <= _tables(engine)
    engine.dispose()


def test_invite_constraints(url):
    migrate.upgrade_head(url)
    engine = sa.create_engine(sync_url(url))
    _seed(engine)
    ins = (
        "insert into group_invites (id, group_id, invitee_user_id, invitee_email, inviter_id, status, expires_at)"
        " values (gen_random_uuid(), 'g-design', :u, :e, 'u-kenji', :s, now() + interval '7 days')"
    )
    with pytest.raises(sa.exc.IntegrityError):  # neither a user nor an email
        _ex(engine, ins, u=None, e=None, s="pending")
    _ex(engine, ins, u="u-ana", e=None, s="pending")
    with pytest.raises(sa.exc.IntegrityError):  # a second pending invite for the same person and group
        _ex(engine, ins, u="u-ana", e=None, s="pending")
    _ex(engine, ins, u="u-ana", e=None, s="declined")  # answered ones do not count
    _ex(engine, ins, u=None, e="lea@example.com", s="pending")
    with pytest.raises(sa.exc.IntegrityError):
        _ex(engine, ins, u=None, e="LEA@example.com", s="pending")
    link = (
        "insert into invite_links (id, group_id, token_hash, created_by, expires_at)"
        " values (gen_random_uuid(), 'g-design', repeat('b', 64), 'u-kenji', now())"
    )
    _ex(engine, link)
    with pytest.raises(sa.exc.IntegrityError):
        _ex(engine, link)
    engine.dispose()
