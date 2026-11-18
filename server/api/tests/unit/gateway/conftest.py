"""WP-gateway L1 fixtures: a throwaway Postgres (docker) migrated to head, one database per test."""

import shutil
import subprocess
import time
import uuid

import pytest
import sqlalchemy as sa
from keyconnect_api.db import async_url, migrate, sync_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

PG_IMAGE = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


@pytest.fixture(scope="session")
def pg_base_url():
    if not _docker_ok():
        pytest.skip("docker not available")
    name = f"kc-gw-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            name,
            "-e",
            "POSTGRES_PASSWORD=pw",
            "-p",
            "127.0.0.1::5432",
            PG_IMAGE,
        ],
        check=True,
        capture_output=True,
    )
    try:
        port = subprocess.run(["docker", "port", name, "5432/tcp"], check=True, capture_output=True, text=True)
        url = f"postgresql://postgres:pw@127.0.0.1:{port.stdout.strip().splitlines()[0].rsplit(':', 1)[1]}/postgres"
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


@pytest.fixture
async def sessions(pg_base_url):
    db = f"t_{uuid.uuid4().hex[:10]}"
    engine = sa.create_engine(sync_url(pg_base_url), isolation_level="AUTOCOMMIT")
    with engine.connect() as c:
        c.execute(sa.text(f"create database {db}"))
    engine.dispose()
    url = pg_base_url.rsplit("/", 1)[0] + f"/{db}"
    migrate.upgrade_head(url)
    aengine = create_async_engine(async_url(url))
    yield async_sessionmaker(aengine, expire_on_commit=False)
    await aengine.dispose()
