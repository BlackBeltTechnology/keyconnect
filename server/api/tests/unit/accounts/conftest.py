"""WP-accounts L1 fixtures: fake provider OAuth (in-process ASGI), provider client on it, key ring, throwaway
Postgres (Docker, schema at head), fakeredis, fake LiteLLM `/model/*`, and a wired `Deps` with a fake clock."""

import json
from typing import Any

import fakeredis
import httpx
import pytest
from fake_oauth import FakeOAuth
from kc_people import person
from keyconnect_api.accounts import crypto, definitions, quota
from keyconnect_api.accounts.oauth import ProviderClient
from keyconnect_api.accounts.service import Deps
from keyconnect_api.db import async_url
from keyconnect_api.db.models import Group
from keyconnect_api.litellm_admin.client import LiteLLM
from keyconnect_api.sharing import hooks as sharing_hooks
from keyconnect_api.sharing import service as sharing_service
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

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
        self.health: Any = {"status": "success", "result": {}}  # `/health/test_connection` answer, or f(body)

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
            return httpx.Response(200, json=self.health(body) if callable(self.health) else self.health)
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
        s.add_all([Group(id="g-platform", name="platform"), Group(id="g-data", name="data")])
        await s.flush()
        for uid, g in (("ben", "g-platform"), ("priya", "g-platform"), ("ana", "g-data")):
            await person(s, uid, g)
    sharing_service.set_deps(sharing_service.Deps(sessions=sessions, redis=r, clock=clock))  # disconnect -> sharing
    yield Deps(sessions=sessions, redis=r, litellm=ll, provider=provider, ring=ring, clock=clock)
    await sharing_hooks.drain()
    sharing_service.set_deps(None)
    await ll.aclose()


@pytest.fixture(autouse=True)
def plan_reading(monkeypatch):
    """Until the quota stream's `read_usage` / `no_plan` are merged: a key whose usage nobody can read."""
    if hasattr(quota, "read_usage"):
        return

    async def read_usage(deps, definition, credential):
        return None

    monkeypatch.setattr(quota, "read_usage", read_usage, raising=False)
    monkeypatch.setattr(quota, "no_plan", lambda definition, body: False, raising=False)
