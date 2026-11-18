"""L1 rollback guard on a throwaway Postgres (tasks 3.69, 13.21 logic): `schema.release` records the newest
KeyConnect version that migrated; a version more than one minor below it refuses to migrate or start; a schema
written by a newer version (unknown Alembic revision) is left as is for the previous minor."""

import asyncio
import shutil
import subprocess
import time
import uuid

import pytest
import sqlalchemy as sa
from keyconnect_api.db import migrate, sync_url

IMAGE = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"
MSG = "rollback beyond one minor; restore the backup"


@pytest.fixture
def pg_url():
    if not shutil.which("docker") or subprocess.run(["docker", "info"], check=False, capture_output=True).returncode:
        pytest.skip("docker not available")
    name = f"kc-rollback-{uuid.uuid4().hex[:8]}"
    run = ["docker", "run", "-d", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD=pw", "-p", "127.0.0.1::5432", IMAGE]
    subprocess.run(run, check=True, capture_output=True)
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
                time.sleep(0.3)
        engine.dispose()
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


def _release(url: str) -> str | None:
    engine = sa.create_engine(sync_url(url))
    with engine.connect() as c:
        row = c.execute(sa.text("select value->>'version' from settings where key = 'schema.release'")).first()
    engine.dispose()
    return row[0] if row else None


def _future_schema(url: str, version: str) -> None:
    """What a newer release leaves behind: an Alembic revision this code does not know, and its version."""
    engine = sa.create_engine(sync_url(url))
    with engine.begin() as c:
        c.execute(sa.text("update alembic_version set version_num = 'ffff_future_release'"))
        c.execute(
            sa.text(
                "update settings set value = jsonb_build_object('version', cast(:v as text))"
                " where key = 'schema.release'"
            ),
            {"v": version},
        )
    engine.dispose()


def test_records_newest_release(pg_url):
    migrate.upgrade_head(pg_url, version="0.9.0")
    assert _release(pg_url) == "0.9.0"
    migrate.upgrade_head(pg_url, version="0.10.0")
    assert _release(pg_url) == "0.10.0"
    migrate.upgrade_head(pg_url, version="0.9.1")  # one minor back: allowed, record unchanged
    assert _release(pg_url) == "0.10.0"
    migrate.upgrade_head(pg_url, version="dev")  # dev builds neither record nor check
    assert _release(pg_url) == "0.10.0"


def test_previous_minor_runs_on_newer_schema_two_minors_refused(pg_url):
    migrate.upgrade_head(pg_url, version="0.9.0")
    _future_schema(pg_url, "0.10.0")
    migrate.upgrade_head(pg_url, version="0.9.0")  # unknown newer revision: left as is, no error
    migrate.check_rollback(pg_url, "0.9.0")
    with pytest.raises(migrate.RollbackRefused, match=MSG):
        migrate.check_rollback(pg_url, "0.8.0")
    with pytest.raises(migrate.RollbackRefused, match=MSG):
        migrate.upgrade_head(pg_url, version="0.8.0")
    with pytest.raises(migrate.RollbackRefused, match=MSG):
        migrate.check_rollback(pg_url, "0.10.0-rc.1".replace("0.10", "0.8"))


def test_major_rollback_refused(pg_url):
    migrate.upgrade_head(pg_url, version="1.0.0")
    with pytest.raises(migrate.RollbackRefused, match=MSG):
        migrate.check_rollback(pg_url, "0.9.0")


def test_api_start_guard(pg_url, monkeypatch):
    migrate.upgrade_head(pg_url, version="0.10.0")
    monkeypatch.setenv("KEYCONNECT_DATABASE_URL", pg_url)
    monkeypatch.setenv("KEYCONNECT_VERSION", "0.9.0")
    asyncio.run(migrate.guard_start())
    monkeypatch.setenv("KEYCONNECT_VERSION", "0.8.0")
    with pytest.raises(migrate.RollbackRefused, match=MSG):
        asyncio.run(migrate.guard_start())
