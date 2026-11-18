"""Migration round trip on a throwaway Postgres 18 (skipped without Docker).

upgrade head -> schema equals the models (autogenerate diff empty) -> audit rows are append-only
-> downgrade base -> upgrade head again.
"""

import shutil
import subprocess
import time
import uuid

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from keyconnect_api.db import migrate, models, sync_url

IMAGE = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


@pytest.fixture(scope="module")
def pg_url():
    if not _docker_ok():
        pytest.skip("docker not available")
    name = f"kc-migr-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD=pw", "-p", "127.0.0.1::5432", IMAGE],
        check=True,
        capture_output=True,
    )
    try:
        port = subprocess.run(["docker", "port", name, "5432/tcp"], check=True, capture_output=True, text=True)
        url = f"postgresql://postgres:pw@127.0.0.1:{port.stdout.strip().rsplit(':', 1)[1]}/postgres"
        engine = sa.create_engine(sync_url(url))
        deadline = time.time() + 60
        while True:
            try:
                with engine.connect() as c:
                    c.execute(sa.text("select 1"))
                break
            except sa.exc.OperationalError:
                if time.time() > deadline:
                    raise
                time.sleep(0.5)
        engine.dispose()
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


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
