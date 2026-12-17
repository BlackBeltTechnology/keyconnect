"""WP-sync L1 fixtures: throwaway Postgres (Docker, schema at head), fakeredis, fake LiteLLM management API
(httpx MockTransport with in-memory keys/teams/users), the membership service (`svc`) on a wired `Sync`, and
`people` to seed records through it."""

import json
from typing import Any

import fakeredis
import httpx
import pytest
from keyconnect_api.db import async_url
from keyconnect_api.db.models import Group
from keyconnect_api.identity.membership import ADMIN, Actor, MembershipService
from keyconnect_api.identity.sync import Sync
from keyconnect_api.litellm_admin.client import LiteLLM
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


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


ROOT = Actor("u-root", "test")


class People:
    """Seeds membership records through the membership service (with effects): `group(gid, name)` creates a group
    with a fixed id, `user(uid, home, ask=..., admin=..., suspended=...)` signs a person in and applies the rest."""

    def __init__(self, svc: MembershipService):
        self.svc, self.sessions = svc, svc.sessions

    async def group(self, gid: str, name: str | None = None) -> str:
        async with self.sessions() as s:
            s.add(Group(id=gid, name=name or gid))
            await s.commit()
        await self.svc._group_effects(gid)
        return gid

    async def user(
        self,
        uid: str,
        home: str | None = None,
        *,
        ask: tuple[str, ...] = (),
        admin: bool = False,
        suspended: bool = False,
        email: str | None = None,
    ) -> str:
        await self.svc.signed_in(
            uid, email=email or f"{uid}@example.com", email_verified=True, name=uid.title(), username=uid
        )
        if home:
            await self.svc.set_home(ROOT, uid, home)
        for g in ask:
            await self.svc.add_ask_only(ROOT, uid, g)
        if admin:
            await self.svc.grant(ROOT, uid, ADMIN)
        if suspended:
            await self.svc.suspend(ROOT, uid)
        return uid


@pytest.fixture
def sync(litellm, redis, sessions) -> Sync:
    return Sync(litellm, redis, sessions)


@pytest.fixture
def svc(sync) -> MembershipService:
    return MembershipService(sync)


@pytest.fixture
def people(svc) -> People:
    return People(svc)
