"""WP-kpi L1 fixtures: throwaway Postgres (schema at head) and real Redis (stream XINFO semantics), both in Docker
and skipped without it; request-event helpers; an ASGI client of the app with the web principal overridden."""

import shutil
import subprocess
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import redis.asyncio as aioredis
import sqlalchemy as sa
from keyconnect_api.db import async_url, migrate, sync_url
from keyconnect_api.db.models import Group, RequestEventRow, User
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

PG_IMAGE = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"
REDIS_IMAGE = "redis:8-alpine@sha256:7958cfbb9d152f87dadfbc89f1b0b15938f0b81ff8982feb327476f4911935c3"
PEOPLE = {"ana": "g-platform", "ben": "g-platform", "cara": "g-platform", "olga": "g-data", "dan": "g-data"}


def _docker_ok() -> bool:
    return (
        bool(shutil.which("docker"))
        and subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0
    )


def _container(image: str, port: str, *env: str) -> tuple[str, int]:
    if not _docker_ok():
        pytest.skip("docker not available")
    name = f"kc-kpi-{uuid.uuid4().hex[:8]}"
    args = ["docker", "run", "-d", "--rm", "--name", name, *env, "-p", f"127.0.0.1::{port}", image]
    subprocess.run(args, check=True, capture_output=True)
    out = subprocess.run(["docker", "port", name, f"{port}/tcp"], check=True, capture_output=True, text=True)
    return name, int(out.stdout.strip().splitlines()[0].rsplit(":", 1)[1])


@pytest.fixture(scope="session")
def pg_base_url():
    name, port = _container(PG_IMAGE, "5432", "-e", "POSTGRES_PASSWORD=pw")
    try:
        url = f"postgresql://postgres:pw@127.0.0.1:{port}/postgres"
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


@pytest.fixture(scope="session")
def redis_url():
    name, port = _container(REDIS_IMAGE, "6379")
    try:
        import redis as sync_redis

        deadline = time.time() + 30
        while True:  # the port is published before redis accepts commands
            try:
                sync_redis.Redis(port=port, socket_timeout=2).ping()
                break
            except sync_redis.exceptions.ConnectionError:
                if time.time() > deadline:
                    raise
                time.sleep(0.2)
        yield f"redis://127.0.0.1:{port}/0"
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


@pytest.fixture
def pg_url(pg_base_url):
    db = f"t_{uuid.uuid4().hex[:10]}"
    engine = sa.create_engine(sync_url(pg_base_url), isolation_level="AUTOCOMMIT")
    with engine.connect() as c:
        c.execute(sa.text(f"create database {db}"))
    engine.dispose()
    url = pg_base_url.rsplit("/", 1)[0] + f"/{db}"
    migrate.upgrade_head(url)
    return url


@pytest.fixture
async def sessions(pg_url):
    engine = create_async_engine(async_url(pg_url))
    made = async_sessionmaker(engine, expire_on_commit=False)
    async with made() as s, s.begin():
        s.add_all(
            [Group(id="g-platform", name="platform", path="/platform"), Group(id="g-data", name="data", path="/data")]
        )
        await s.flush()
        for uid, g in PEOPLE.items():
            s.add(User(id=uid, username=uid, display_name=uid.title(), group_state="one", group_id=g))
    yield made
    await engine.dispose()


@pytest.fixture
async def redis(redis_url):
    r = aioredis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=10)
    await r.flushdb()
    yield r
    await r.aclose()


def ev(request_id: str | None = None, ts: datetime | float | None = None, **kw: Any) -> dict[str, Any]:
    """One request_events row (defaults: Ana, platform, own source, success)."""
    if isinstance(ts, float | int):
        ts = datetime.fromtimestamp(ts, UTC)
    row: dict[str, Any] = {
        "request_id": request_id or uuid.uuid4().hex,
        "ts": ts or datetime.now(UTC),
        "user_id": "ana",
        "group_id": "g-platform",
        "source": "own",
        "model": "anthropic/claude-sonnet-4-5",
        "provider_family": "anthropic",
        "dialect": "messages",
        "status_class": "success",
        "origin": "none",
        "http_status": 200,
    }
    row.update(kw)
    return row


async def add_rows(sessions, rows: list[dict[str, Any]]) -> None:
    async with sessions() as s, s.begin():
        await s.execute(sa.insert(RequestEventRow), rows)


NOW = datetime(2027, 3, 10, 14, 20, tzinfo=UTC).timestamp()


class Clock:
    def __init__(self) -> None:
        self.t = NOW

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def api(sessions, redis, clock):
    from keyconnect_api.app import create_app
    from keyconnect_api.auth import Principal, web_principal
    from keyconnect_api.kpi import service

    service.set_sessions(sessions)
    service.set_test_deps(redis, clock)
    app = create_app()
    who = {"p": Principal("ana", "g-platform", "one", False, "web")}
    app.dependency_overrides[web_principal] = lambda: who["p"]

    def as_(user: str, group: str | None = "g-platform", admin: bool = False, state: str | None = None) -> None:
        who["p"] = Principal(user, group, state or ("one" if group else "none"), admin, "web")  # type: ignore[arg-type]

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://kc") as c:
        c.as_ = as_  # type: ignore[attr-defined]
        yield c
    service.set_sessions(None)
    service.set_test_deps(None, None)
