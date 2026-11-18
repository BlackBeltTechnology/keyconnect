"""WP-sharing L1 fixtures: throwaway Postgres (Docker, schema at head), fakeredis with Lua, fake clock, a
wired sharing `Deps` with users and helpers to add accounts, gifts and windows, and an ASGI client of the
app with the desktop principal overridden."""

import shutil
import subprocess
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import fakeredis
import httpx
import pytest
import sqlalchemy as sa
from keyconnect_api.db import async_url, migrate, sync_url
from keyconnect_api.db.models import Account, Gift, Group, GroupSharingRules, QuotaSnapshot, User
from keyconnect_api.sharing import hooks, service
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

IMAGE = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"
T0 = 1_800_000_000.0
PEOPLE = {
    "ben": "g-platform",
    "priya": "g-platform",
    "kenji": "g-platform",
    "tomas": "g-platform",
    "ana": "g-platform",
    "cara": "g-platform",
    "dan": "g-platform",
    "olga": "g-data",
}


def _docker_ok() -> bool:
    return (
        bool(shutil.which("docker"))
        and subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0
    )


@pytest.fixture(scope="session")
def pg_base_url():
    if not _docker_ok():
        pytest.skip("docker not available")
    name = f"kc-share-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD=pw", "-p", "127.0.0.1::5432", IMAGE],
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
def pg_url(pg_base_url):
    db = f"t_{uuid.uuid4().hex[:10]}"
    engine = sa.create_engine(sync_url(pg_base_url), isolation_level="AUTOCOMMIT")
    with engine.connect() as c:
        c.execute(sa.text(f"create database {db}"))
    engine.dispose()
    url = pg_base_url.rsplit("/", 1)[0] + f"/{db}"
    migrate.upgrade_head(url)
    return url


class Clock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s

    def dt(self) -> datetime:
        return datetime.fromtimestamp(self.t, UTC)


@pytest.fixture
def clock() -> Clock:
    return Clock()


class World:
    """Test data helpers over the wired deps."""

    def __init__(self, deps: service.Deps, clock: Clock) -> None:
        self.deps, self.clock = deps, clock
        self.sessions, self.redis = deps.sessions, deps.redis

    async def rules(self, group_id: str = "g-platform", **r: Any) -> None:
        async with self.sessions() as s, s.begin():
            await s.merge(GroupSharingRules(group_id=group_id, rules=r, valid=True))

    async def account(
        self,
        owner: str,
        label: str = "Claude Max 20x",
        plan: str = "subscription_window",
        limit_pct: int | None = 60,
        status: str = "active",
        budget: int | None = None,
        windows: tuple[str, ...] = ("5h", "7d"),
        provider: str = "claude",
        **kw: Any,
    ) -> uuid.UUID:
        aid = uuid.uuid4()
        async with self.sessions() as s, s.begin():
            s.add(
                Account(
                    id=aid,
                    owner_id=owner,
                    group_id=PEOPLE[owner],
                    provider_id=provider,
                    provider_version=1,
                    family="anthropic",
                    plan=plan,
                    label=label,
                    provider_account_id=f"{owner}-{aid.hex[:6]}",
                    status=status,
                    limit_pct=limit_pct,
                    weekly_budget_usd=budget,
                    sharing_enabled=True,
                    connected_at=self.clock.dt(),
                    deployment_id=f"dep-{aid.hex[:8]}",
                    **kw,
                )
            )
            for w in windows:
                s.add(QuotaSnapshot(account_id=aid, window=w, used_pct=0, source="header", observed_at=self.clock.dt()))
        return aid

    async def gift(
        self, account_id: uuid.UUID, receiver: str, amount: float | str, approved_s: float = 0, unit: str = "pct"
    ) -> uuid.UUID:
        gid = uuid.uuid4()
        async with self.sessions() as s, s.begin():
            a = await s.get(Account, account_id)
            assert a is not None
            s.add(
                Gift(
                    id=gid,
                    group_id=a.group_id,
                    account_id=account_id,
                    giver_id=a.owner_id,
                    receiver_id=receiver,
                    amount=Decimal(str(amount)),
                    unit=unit,
                    status="active",
                    approved_at=self.clock.dt() + timedelta(seconds=approved_s),
                )
            )
        return gid


@pytest.fixture
async def deps(pg_url, clock):
    engine = create_async_engine(async_url(pg_url))
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    async with sessions() as s, s.begin():
        s.add_all(
            [Group(id="g-platform", name="platform", path="/platform"), Group(id="g-data", name="data", path="/data")]
        )
        await s.flush()
        for uid, g in PEOPLE.items():
            s.add(User(id=uid, username=uid, display_name=uid.title(), group_state="one", group_id=g))
    d = service.Deps(sessions=sessions, redis=r, clock=clock)
    service.set_deps(d)
    yield d
    await hooks.drain()
    service.set_deps(None)
    await engine.dispose()


@pytest.fixture
def world(deps, clock) -> World:
    return World(deps, clock)


@pytest.fixture
async def api(deps):
    from keyconnect_api.app import create_app
    from keyconnect_api.auth import Principal, app_principal, web_csrf, web_principal

    app = create_app()
    who = {"p": Principal("ben", "g-platform", "one", False, "app")}
    app.dependency_overrides[app_principal] = lambda: who["p"]
    app.dependency_overrides[web_principal] = lambda: who["p"]
    app.dependency_overrides[web_csrf] = lambda: None

    def as_(user: str, group: str | None = "g-platform") -> None:
        who["p"] = Principal(user, group, "one" if group else "none", False, "app")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://kc") as c:
        c.as_ = as_  # type: ignore[attr-defined]
        yield c
