"""WP-sync L1 fixtures: throwaway Postgres (Docker, schema at head), fakeredis, fake LiteLLM management API
(httpx MockTransport with in-memory keys/teams/users), fake Keycloak admin client, and a wired `Sync`."""

import json
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import fakeredis
import httpx
import pytest
import sqlalchemy as sa
from keyconnect_api.db import async_url, migrate, sync_url
from keyconnect_api.identity.keycloak import GroupSnap, UserSnap
from keyconnect_api.identity.sync import Sync
from keyconnect_api.litellm_admin.client import LiteLLM
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

IMAGE = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


@pytest.fixture(scope="session")
def pg_base_url():
    if not _docker_ok():
        pytest.skip("docker not available")
    name = f"kc-sync-{uuid.uuid4().hex[:8]}"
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
                time.sleep(0.3)
        engine.dispose()
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


@pytest.fixture
def pg_url(pg_base_url):
    """A fresh database per test, schema at head."""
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


@pytest.fixture
def redis():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


class FakeLiteLLM:
    """Just enough of LiteLLM's management API. `fail[path] = status` makes that path fail;
    `fail_n[path] = n` makes its next n calls fail with 503."""

    def __init__(self):
        self.keys: dict[str, dict[str, Any]] = {}
        self.teams: dict[str, dict[str, Any]] = {}
        self.users: dict[str, dict[str, Any]] = {}
        self.models: dict[str, dict[str, Any]] = {}  # deployment id -> {model_name, litellm_params, model_info}
        self.router_settings: dict[str, Any] = {}  # GET /router/settings current_values, /config/update
        self.guardrails: dict[str, dict[str, Any]] = {}  # id -> {guardrail_id, guardrail_name, litellm_params}
        self.calls: list[tuple[str, str, Any]] = []
        self.fail: dict[str, int] = {}
        self.fail_n: dict[str, int] = {}
        self.deleted: set[str] = set()

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        self.calls.append((request.method, path, body))
        if path in self.fail:
            return httpx.Response(self.fail[path], json={"error": "injected"})
        if self.fail_n.get(path, 0) > 0:
            self.fail_n[path] -= 1
            return httpx.Response(503, json={"error": "injected"})
        h = body.get("key")
        if path == "/key/info":
            kh = request.url.params["key"]
            k = self.keys.get(kh)
            if kh in self.deleted:  # LiteLLM answers its deleted-key record
                k = {"token": None, "deleted_at": "2026-01-01T00:00:00Z", "status": "deleted", "blocked": True}
            return httpx.Response(200, json={"info": k}) if k else httpx.Response(404, json={"error": "nf"})
        if path == "/key/generate":
            import hashlib

            kh = hashlib.sha256(body["key"].encode()).hexdigest()
            self.keys.setdefault(
                kh,
                {
                    "token": kh,
                    "team_id": body.get("team_id"),
                    "blocked": False,
                    "metadata": body.get("metadata", {}),
                    "rpm_limit": body.get("rpm_limit"),
                    "max_parallel_requests": body.get("max_parallel_requests"),
                },
            )
            return httpx.Response(200, json={"key": body["key"], "token_id": kh, "team_id": body.get("team_id")})
        if path in ("/key/block", "/key/unblock", "/key/update"):
            if h not in self.keys:
                return httpx.Response(404, json={"error": "nf"})
            if path == "/key/update":
                self.keys[h].update({k: v for k, v in body.items() if k != "key"})
            else:
                self.keys[h]["blocked"] = path == "/key/block"
            return httpx.Response(200, json=self.keys[h])
        if path == "/key/delete":
            found = [k for k in body["keys"] if k in self.keys]
            if not found:
                return httpx.Response(404, json={"error": "No keys found"})
            for k in found:
                del self.keys[k]
                self.deleted.add(k)
            return httpx.Response(200, json={"deleted_keys": found})
        if path == "/key/list":
            return httpx.Response(200, json={"keys": list(self.keys.values()), "total_pages": 1})
        if path == "/team/list":
            return httpx.Response(200, json=list(self.teams.values()))
        if path == "/team/new":
            tid = f"team-{len(self.teams) + 1}"
            self.teams[tid] = {"team_id": tid, **body}
            return httpx.Response(200, json=self.teams[tid])
        if path == "/team/update":
            self.teams[body["team_id"]].update(body)
            return httpx.Response(200, json=self.teams[body["team_id"]])
        if path == "/team/block":
            self.teams[body["team_id"]]["blocked"] = True
            return httpx.Response(200, json=self.teams[body["team_id"]])
        if path == "/v2/model/info":
            return httpx.Response(200, json={"data": list(self.models.values()), "total_pages": 1})
        if path == "/model/new":
            mid = body["model_info"]["id"]
            self.models[mid] = {**body, "model_info": {**body["model_info"], "db_model": True}}
            return httpx.Response(200, json={"model_id": mid})
        if path == "/model/update":
            mid = body["model_info"]["id"]
            if mid not in self.models:
                return httpx.Response(404, json={"error": "nf"})
            m = self.models[mid]
            m["model_info"].update(body["model_info"])
            m["litellm_params"].update(body.get("litellm_params") or {})
            return httpx.Response(200, json=m)
        if path == "/model/delete":
            self.models.pop(body["id"], None)
            return httpx.Response(200, json={})
        if path == "/router/settings":
            return httpx.Response(200, json={"current_values": self.router_settings})
        if path == "/config/update":
            self.router_settings.update(body.get("router_settings") or {})
            return httpx.Response(200, json={})
        if path == "/v2/guardrails/list":
            return httpx.Response(200, json={"guardrails": list(self.guardrails.values())})
        if path.startswith("/guardrails/") and request.method == "PATCH":
            g = self.guardrails[path.rsplit("/", 1)[1]]
            g["litellm_params"].update(body.get("litellm_params") or {})
            return httpx.Response(200, json=g)
        if path == "/user/list":
            return httpx.Response(200, json={"users": list(self.users.values())})
        if path == "/user/new":
            self.users[body["user_id"]] = body
            return httpx.Response(200, json=body)
        if path == "/user/delete":
            for u in body["user_ids"]:
                self.users.pop(u, None)
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"error": f"no fake for {path}"})

    def writes(self, path: str) -> list[Any]:
        return [b for m, p, b in self.calls if p == path and m == "POST"]


@pytest.fixture
def fake_litellm() -> FakeLiteLLM:
    return FakeLiteLLM()


@pytest.fixture
def litellm(fake_litellm) -> LiteLLM:
    return LiteLLM(
        "http://litellm:4000", "sk-master", http=httpx.AsyncClient(transport=httpx.MockTransport(fake_litellm.handler))
    )


@dataclass
class FakeKeycloak:
    """In-memory realm: `groups[id] = GroupSnap`, `users[id] = UserSnap`. `down` raises unavailable."""

    groups_: dict[str, GroupSnap] = field(default_factory=dict)
    users: dict[str, UserSnap] = field(default_factory=dict)
    reads: list[str] = field(default_factory=list)
    down: bool = False

    def group(self, gid: str, name: str, sharing: str | None = None, parent: str | None = None) -> GroupSnap:
        path = (self.groups_[parent].path if parent else "") + f"/{name}"
        self.groups_[gid] = GroupSnap(gid, name, path, parent, sharing)
        return self.groups_[gid]

    def user(self, uid: str, *gids: str, enabled: bool = True, admin: bool = False) -> UserSnap:
        self.users[uid] = UserSnap(
            uid, uid, f"{uid}@test.invalid", uid.title(), enabled, admin, {g: self.groups_[g].path for g in gids}
        )
        return self.users[uid]

    def _check(self):
        if self.down:
            from keyconnect_api.identity.keycloak import KeycloakUnavailable

            raise KeycloakUnavailable("down")

    async def groups(self):
        self._check()
        return list(self.groups_.values())

    async def user_ids(self):
        self._check()
        return list(self.users)

    async def get_user(self, uid):
        self._check()
        self.reads.append(uid)
        return self.users.get(uid)


class _KcAdapter:
    def __init__(self, fake: FakeKeycloak):
        self.fake = fake

    async def groups(self):
        return await self.fake.groups()

    async def user_ids(self):
        return await self.fake.user_ids()

    async def user(self, uid):
        return await self.fake.get_user(uid)


@pytest.fixture
def keycloak() -> FakeKeycloak:
    return FakeKeycloak()


@pytest.fixture
def sync(keycloak, litellm, redis, sessions) -> Sync:
    return Sync(_KcAdapter(keycloak), litellm, redis, sessions)  # type: ignore[arg-type]
