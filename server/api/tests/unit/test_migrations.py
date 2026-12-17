"""Migration round trip on a throwaway Postgres 18 (skipped without Docker).

upgrade head -> schema equals the models (autogenerate diff empty) -> audit rows are append-only
-> downgrade base -> upgrade head again.
"""

import uuid

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from keyconnect_api.db import migrate, models, sync_url


@pytest.fixture(scope="module")
def pg_url(pg_db):
    """An empty database (no schema) on the shared Postgres, kept for the module."""
    return pg_db(head=False)


def _diff(engine):
    with engine.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), models.Base.metadata)


def test_round_trip(pg_url):
    engine = sa.create_engine(sync_url(pg_url))
    migrate.upgrade_head(pg_url)
    assert _diff(engine) == []
    with engine.begin() as c:
        c.execute(sa.text("insert into audit_events (actor, action, source) values ('u1', 'key.create', 'web')"))
    for stmt in ("update audit_events set actor = 'x'", "delete from audit_events"):
        with pytest.raises(sa.exc.DBAPIError, match="append-only"), engine.begin() as c:
            c.execute(sa.text(stmt))
    migrate.downgrade_base(pg_url)
    with engine.connect() as c:
        names = set(sa.inspect(c).get_table_names())
    assert names <= {"alembic_version"}
    migrate.upgrade_head(pg_url)
    assert _diff(engine) == []
    engine.dispose()


def test_0004_renames_listed_duplicate_key_names(pg_url):
    """Keys made twice by the double-submit bug get distinct names before the unique index (oldest keeps its name);
    revoked keys are left alone."""
    from alembic import command

    migrate.downgrade_base(pg_url)
    command.upgrade(migrate.config(pg_url), "0003")
    engine = sa.create_engine(sync_url(pg_url))
    t = models.ApiKey.__table__
    with engine.begin() as c:
        c.execute(  # 0003 shape (0.4.0 users), not the current model
            sa.text(
                "insert into users (id, username, display_name, enabled, group_state, is_admin, notification_prefs)"
                " values ('u1', 'u1', 'U1', true, 'none', false, '{}')"
            )
        )
        for i, (name, status) in enumerate(
            [("Boti2", "active"), ("Boti2", "active"), ("boti2", "suspended"), ("Boti2", "revoked"), ("ci", "active")]
        ):
            c.execute(
                t.insert().values(
                    id=uuid.uuid4(),
                    user_id="u1",
                    name=name,
                    prefix="sk-kc-x",
                    token_hash=f"h{i}",
                    status=status,
                    created_at=sa.text(f"now() + interval '{i} second'"),
                )
            )
    migrate.upgrade_head(pg_url)
    with engine.connect() as c:
        rows = c.execute(sa.select(t.c.name, t.c.status).order_by(t.c.created_at)).all()
    assert [tuple(r) for r in rows] == [
        ("Boti2", "active"),
        ("Boti2 (2)", "active"),
        ("boti2 (3)", "suspended"),
        ("Boti2", "revoked"),
        ("ci", "active"),
    ]
    assert _diff(engine) == []
    engine.dispose()
