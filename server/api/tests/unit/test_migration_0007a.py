"""0007a (group-admins-and-admin-plugin D4, D17): `invite_links`, expand only.

Up and down on an empty and on a populated 0006 database; the populated rows survive both ways. Token
hashes are unique. 0022e: emails stored so far count as confirmed; `group_invites` of unreleased builds goes.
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
    assert not {"invite_links"} & _tables(engine)
    migrate.upgrade_head(url)
    assert {"invite_links"} <= _tables(engine)
    if populated:
        _ex(
            engine,
            "insert into invite_links (id, group_id, token_hash, created_by, expires_at, max_uses)"
            " values (gen_random_uuid(), 'g-design', repeat('a', 64), 'u-kenji', now() + interval '7 days', 10)",
        )
    command.downgrade(migrate.config(url), "0006")
    assert not {"invite_links"} & _tables(engine)
    if populated:
        assert _ex(engine, "select count(*) from memberships").scalar() == 1
    migrate.upgrade_head(url)  # and up again
    assert {"invite_links"} <= _tables(engine)
    engine.dispose()


def test_invite_link_tokens_are_unique(url):
    migrate.upgrade_head(url)
    engine = sa.create_engine(sync_url(url))
    _seed(engine)
    link = (
        "insert into invite_links (id, group_id, token_hash, created_by, expires_at)"
        " values (gen_random_uuid(), 'g-design', repeat('b', 64), 'u-kenji', now())"
    )
    _ex(engine, link)
    with pytest.raises(sa.exc.IntegrityError):
        _ex(engine, link)
    engine.dispose()


def test_0022e_marks_known_emails_and_drops_unreleased_invites(url):
    engine = sa.create_engine(sync_url(url))
    command.upgrade(migrate.config(url), "0021e")
    _seed(engine)
    _ex(engine, "create table group_invites (id int)")
    migrate.upgrade_head(url)
    assert "group_invites" not in _tables(engine)
    assert _ex(engine, "select bool_and(email_verified) from users").scalar() is True
    new = "insert into users (id, username, email, display_name, notification_prefs) values "
    _ex(engine, new + "('u-lea', 'lea', 'lea@example.com', 'Lea', '{}')")
    assert _ex(engine, "select email_verified from users where id = 'u-lea'").scalar() is False
    command.downgrade(migrate.config(url), "0021e")  # 0021e and older read every stored email as confirmed
    assert _ex(engine, "select email from users where id = 'u-lea'").scalar() is None
    engine.dispose()
