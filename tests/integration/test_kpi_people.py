"""L2: People lists every member of the group, also people who never signed in (usage-kpis "People KPIs").

The membership sync mirrors Keycloak group members into `users`/`memberships` (event path and the 5-minute
backstop over every Keycloak user) without creating keys; a person removed from the group drops out of People,
their user row (history) stays. People is read with `kpi.queries.people` inside the api container.
"""

import json

import httpx
import kcmembership as members
import pytest
from kcstack import wait_until
from test_sync_events import admin_client, full_sync, new_group, new_user
from test_sync_keys import _py

READ = """
import asyncio, json, sys, time
from sqlalchemy import delete, func, select
from keyconnect_api.db.models import ApiKey, Membership, User
from keyconnect_api.identity import store
from keyconnect_api.kpi import queries
from keyconnect_api.kpi.buckets import window
op, gid, uid = sys.argv[1:4]
async def main():
    async with store.sessions()() as s:
        if op == "forget":  # as if the sync had never seen the user
            await s.execute(delete(User).where(User.id == uid))
            await s.commit()
            print("{}")
            return
        body = await queries.people(s, queries.Scope("group", "test", gid), window("24h", time.time()))
        u = await s.get(User, uid)
        groups = list((await s.execute(select(Membership.group_id).where(Membership.user_id == uid))).scalars())
        keys = (await s.execute(select(func.count()).select_from(ApiKey).where(ApiKey.user_id == uid))).scalar()
        print(json.dumps({
            "people": {
                p["person"]["user_id"]: [p["person"]["name"], p["requests"], p["signed_in"]] for p in body["people"]
            },
            "user": None if u is None else [u.email, await store.home_group(s, uid)], "memberships": groups,
            "keys": keys,
        }))
asyncio.run(main())
"""


@pytest.fixture(scope="module")
def kcadm(stack) -> httpx.Client:
    return admin_client(stack)


def read(gid: str, uid: str, op: str = "read") -> dict:
    return json.loads(_py(READ, op, gid, uid))


def test_never_signed_in_member_listed_and_removed(kcadm):
    gid, uid = new_group(kcadm, "team"), new_user(kcadm, "bob")
    members.join(uid, gid)
    assert wait_until(lambda: uid in read(gid, uid)["people"], timeout=15)
    facts = read(gid, uid)
    name = kcadm.get(f"/users/{uid}").json()["username"]
    assert facts["people"][uid] == ["bob Test", 0, False]
    assert facts["user"] == [f"{name}@example.com", gid] and facts["memberships"] == [gid]
    assert facts["keys"] == 0  # mirrored only: no key, nothing in LiteLLM

    members.leave(uid, gid)
    assert wait_until(lambda: uid not in read(gid, uid)["people"], timeout=15)
    facts = read(gid, uid)
    assert facts["user"] == [f"{name}@example.com", None] and facts["memberships"] == []


def test_member_record_survives_without_any_sync(kcadm):
    """People lists every member from KeyConnect's records (no Keycloak sync exists to miss anything): the member
    is listed right after the change and after a reconcile pass."""
    gid, uid = new_group(kcadm, "team"), new_user(kcadm, "cy")
    members.join(uid, gid)
    assert read(gid, uid)["people"][uid] == ["cy Test", 0, False]
    full_sync()
    assert read(gid, uid)["people"][uid] == ["cy Test", 0, False]
