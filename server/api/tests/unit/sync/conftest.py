"""WP-sync L1 fixtures: throwaway Postgres (Docker, schema at head), fakeredis, fake LiteLLM management API
(httpx MockTransport with in-memory keys/teams/users), the membership service (`svc`) on a wired `Sync`, and
`people` to seed records through it."""

import fakeredis
import httpx
import pytest
from fake_litellm import FakeLiteLLM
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
