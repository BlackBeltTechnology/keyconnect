"""Group-admin L1 fixtures: throwaway Postgres (schema at head), fakeredis, the membership service on a `Sync` whose
LiteLLM answers 503 (key effects become pending rows; records, audit and redis-kc are real), an installed
`Runtime`, and an app client whose web principal is resolved from KeyConnect's records for the user named by the
session cookie (`sid-<user>`), with the real CSRF check.

Seeds: groups platform, design, data; ana (group admin of platform), kenji (group admin of design), priya (home
design), ben (home platform), bob (member of platform), boss (realm admin, home platform), lone (no group).
"""

import base64
import types

import fakeredis
import httpx
import pytest
from fastapi import Request
from kc_people import person
from keyconnect_api import settings as settings_mod
from keyconnect_api.app import create_app
from keyconnect_api.auth import resolve, web_principal, web_principal_optional
from keyconnect_api.db import async_url
from keyconnect_api.db.models import Group
from keyconnect_api.identity import service, store
from keyconnect_api.identity.membership import MembershipService
from keyconnect_api.identity.sync import Sync
from keyconnect_api.litellm_admin.client import LiteLLM
from keyconnect_api.security import runtime, sessions
from keyconnect_api.security.oidc import OIDC
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ORIGIN = "https://kc.test"
ENV = {
    "KEYCONNECT_DOMAIN": "kc.test",
    "KEYCONNECT_TEST_CLOCK": "1",
    "KEYCONNECT_SESSION_SECRET": "session-secret",
    "KEYCONNECT_ENCRYPTION_KEY": "k1:" + base64.b64encode(b"\x01" * 32).decode(),
}
GROUPS = {"g-platform": "platform", "g-design": "design", "g-data": "data"}


@pytest.fixture
async def db(pg_url):
    engine = create_async_engine(async_url(pg_url))
    made = async_sessionmaker(engine, expire_on_commit=False)
    store.configure(made)
    yield made
    store.configure(None)
    await engine.dispose()


@pytest.fixture
async def redis():
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    yield r
    await r.aclose()


@pytest.fixture
def svc(db, redis) -> MembershipService:
    down = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(503, json={})))
    sync = Sync(LiteLLM("http://litellm:4000", "sk-master", http=down), redis, db)
    service.set_sync(sync, end_sessions=lambda uid: _noop())
    yield service.membership()
    service.set_sync(None)


async def _noop() -> None:
    return None


@pytest.fixture
async def rt(db, redis, monkeypatch, svc):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    s = settings_mod.load()
    made = runtime.Runtime(s, redis, OIDC(s), db)
    runtime.set_runtime(made)
    yield made
    runtime.set_runtime(None)


@pytest.fixture
async def seeded(db):
    async with db() as s:
        for gid, name in GROUPS.items():
            s.add(Group(id=gid, name=name))
        await s.flush()
        await person(s, "ana", "g-platform", group_admin=True, email="ana@example.com", display_name="Ana Kovacs")
        await person(s, "kenji", "g-design", group_admin=True, email="kenji@example.com", display_name="Kenji Sato")
        await person(s, "priya", "g-design", email="priya@example.com", display_name="Priya Nair")
        await person(s, "ben", "g-platform", email="ben@example.com", display_name="Ben Okafor")
        await person(s, "bob", "g-platform", email="bob@example.com", display_name="Bob Lee")
        await person(s, "boss", "g-platform", admin=True, email="boss@example.com", display_name="Rita Boss")
        await person(s, "lone", None, email="lone@example.com", display_name="Lone Wolf")
        await s.commit()


@pytest.fixture
async def client(rt, seeded):
    app = create_app(web_dist="/nonexistent")

    async def principal(
        request: Request,
    ):  # the session cookie names the user; group, roles and status from the records
        sid = request.cookies.get(sessions.SESSION_COOKIE, "")
        return await resolve(sid.removeprefix("sid-"), "web", sid)

    async def maybe(request: Request):
        return await principal(request) if request.cookies.get(sessions.SESSION_COOKIE) else None

    app.dependency_overrides[web_principal] = principal
    app.dependency_overrides[web_principal_optional] = maybe
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as c:
        yield c


def as_user(rt, user_id: str, csrf: bool = True) -> dict[str, str]:
    sid = f"sid-{user_id}"
    h = {"cookie": f"{sessions.SESSION_COOKIE}={sid}"}
    if csrf:
        h["X-CSRF-Token"] = sessions.csrf_token(rt, sid)
    return h


@pytest.fixture
def ga(rt):
    """Helpers (importlib mode: test modules cannot import conftest)."""
    return types.SimpleNamespace(ORIGIN=ORIGIN, as_user=lambda uid, csrf=True: as_user(rt, uid, csrf))
