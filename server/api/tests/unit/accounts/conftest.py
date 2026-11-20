"""WP-accounts L1 fixtures: fake provider OAuth (in-process ASGI), provider client on it, key ring, throwaway
Postgres (Docker, schema at head), fakeredis, fake LiteLLM `/model/*`, and a wired `Deps` with a fake clock."""

import json
import shutil
import subprocess
import time
import uuid
from typing import Any

import fakeredis
import httpx
import pytest
import sqlalchemy as sa
from fake_oauth import FakeOAuth
from keyconnect_api.accounts import crypto, definitions
from keyconnect_api.accounts.oauth import ProviderClient
from keyconnect_api.accounts.service import Deps
from keyconnect_api.db import async_url, migrate, sync_url
from keyconnect_api.db.models import Group, User
from keyconnect_api.litellm_admin.client import LiteLLM
from keyconnect_api.sharing import hooks as sharing_hooks
from keyconnect_api.sharing import service as sharing_service
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

IMAGE = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"
T0 = 1_800_000_000.0


@pytest.fixture
def fake_oauth() -> FakeOAuth:
    return FakeOAuth()


@pytest.fixture
async def provider(fake_oauth):
    async def public(host: str) -> list[str]:
        return ["93.184.216.34"]  # the guard's address check passes; the transport delivers to the fake

    transport = httpx.ASGITransport(app=fake_oauth.app)
    yield ProviderClient(transport=transport, resolver=public)
    await transport.aclose()


@pytest.fixture
def ring() -> crypto.KeyRing:
    spec = crypto.new_key_spec("k1")
    return crypto.KeyRing("k1", {"k1": crypto._parse(spec)[1]})


def _docker_ok() -> bool:
    return (
        bool(shutil.which("docker"))
        and subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0
    )


@pytest.fixture(scope="session")
def pg_base_url():
    if not _docker_ok():
        pytest.skip("docker not available")
    name = f"kc-acct-{uuid.uuid4().hex[:8]}"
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


@pytest.fixture
async def sessions(pg_url):
    engine = create_async_engine(async_url(pg_url))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


class FakeLiteLLM:
    """`/model/new|update|delete` in memory, `/health/test_connection` answers `health`.
    `fail[path] = [status, ...]` fails the next calls."""

    def __init__(self) -> None:
        self.deployments: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail: dict[str, list[int]] = {}
        self.health: dict[str, Any] = {"status": "success", "result": {}}  # `/health/test_connection` answer

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        self.calls.append((path, body))
        if self.fail.get(path):
            return httpx.Response(self.fail[path].pop(0), json={"error": "injected"})
        if path == "/model/new":
            self.deployments[body["model_info"]["id"]] = body
        elif path == "/model/update":
            dep = self.deployments[body["model_info"]["id"]]
            dep["model_info"].update(body["model_info"])
            dep["litellm_params"].update(body.get("litellm_params") or {})
        elif path == "/model/delete":
            self.deployments.pop(body["id"], None)
        elif path == "/health/test_connection":
            return httpx.Response(200, json=self.health)
        return httpx.Response(200, json={"ok": True})

    def paths(self) -> list[str]:
        return [p for p, _ in self.calls]


@pytest.fixture
def fake_litellm() -> FakeLiteLLM:
    return FakeLiteLLM()


class Clock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def deps(sessions, provider, ring, fake_litellm, clock):
    definitions._quota_headers.clear()  # process memo of the last active definition read
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    ll = LiteLLM("http://litellm", "mk", httpx.AsyncClient(transport=httpx.MockTransport(fake_litellm.handler)))
    async with sessions() as s, s.begin():
        s.add_all(
            [Group(id="g-platform", name="platform", path="/platform"), Group(id="g-data", name="data", path="/data")]
        )
        await s.flush()
        for uid, g in (("ben", "g-platform"), ("priya", "g-platform"), ("ana", "g-data")):
            s.add(User(id=uid, username=uid, display_name=uid.title(), group_state="one", group_id=g))
    sharing_service.set_deps(sharing_service.Deps(sessions=sessions, redis=r, clock=clock))  # disconnect -> sharing
    yield Deps(sessions=sessions, redis=r, litellm=ll, provider=provider, ring=ring, clock=clock)
    await sharing_hooks.drain()
    sharing_service.set_deps(None)
    await ll.aclose()
