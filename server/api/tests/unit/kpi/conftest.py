"""WP-kpi L1 fixtures: throwaway Postgres (schema at head) and real Redis (stream XINFO semantics), both in Docker
and skipped without it; request-event helpers; an ASGI client of the app with the web principal overridden."""

import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import redis.asyncio as aioredis
import sqlalchemy as sa
from keyconnect_api.db import async_url
from keyconnect_api.db.models import Group, RequestEventRow, User
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

PEOPLE = {"ana": "g-platform", "ben": "g-platform", "cara": "g-platform", "olga": "g-data", "dan": "g-data"}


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
