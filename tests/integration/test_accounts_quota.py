# ruff: noqa: F811  (pytest fixtures imported from test_accounts_logins are parameters here)
"""WP-accounts L2: quota snapshots (quota "Plan types", "Window snapshots from headers and usage endpoints").

Gateway half in the `kc` world (redis-kc accounts on the fake provider): a rate-limited account needs no snapshot,
a malformed header leaves the snapshot alone. Poll half on the accounts overlay (`accounts_compose.yaml`): a stalled
then failing usage endpoint leaves no snapshot and the next poll waits 15 minutes.

Tasks 7.4, 7.13, 7.58.
"""

import json
import time
import uuid

import httpx
from kcstack import LITELLM, wait_until
from test_accounts_logins import _login, _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_websec_bff import user  # noqa: F401  (fixture)

URL = LITELLM["a"]


def _chat(key: str, model: str) -> httpx.Response:
    return httpx.post(
        f"{URL}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": f"hi {uuid.uuid4().hex[:6]}"}]},
        timeout=60,
    )


def _upstream(fake) -> list[str]:
    return [r["body"]["model"] for r in fake.requests()]


def _no_windows(kc, aid: str) -> None:
    kc.r.delete(f"kc:win:{aid}:5h", f"kc:acct:{aid}:windows")


def test_7_4_rate_limited_account_without_snapshot_is_served(kc, fake, clock):
    priya = kc.user("priya", "platform")
    a = kc.account("R", kc.id("ana"), "platform", plan="rate_limited", parallel_limit=4, used_pct=0.0)
    _no_windows(kc, a)
    clock.advance(24 * 3600)  # 24 h after connect, still no snapshot
    r = _chat(kc.key(priya), kc.model)
    assert r.status_code == 200, r.text
    assert _upstream(fake) == [a]
    assert not kc.r.keys(f"kc:win:{a}:*")


def test_7_13_malformed_header_leaves_the_snapshot(kc, fake):
    ben_ = kc.user("ben", "platform")
    params = {"model": "anthropic/{aid}", "api_base": "http://fake-provider:9000", "api_key": "fake"}
    a = kc.account(
        "C", kc.id("ana"), "platform", used_pct=10.0, quota_headers="anthropic_unified", litellm_params=params
    )
    before = kc.r.hgetall(f"kc:win:{a}:5h")
    fake.set(
        a,
        headers={
            "anthropic-ratelimit-unified-5h-utilization": "abc",
            "anthropic-ratelimit-unified-5h-reset": str(int(time.time()) + 3600),
        },
    )
    body = {"model": kc.model, "max_tokens": 16, "messages": [{"role": "user", "content": "hi"}]}
    r = httpx.post(
        f"{URL}/v1/messages",
        headers={"Authorization": f"Bearer {kc.key(ben_)}", "anthropic-version": "2023-06-01"},
        json=body,
        timeout=60,
    )
    assert r.status_code == 200, r.text
    assert r.json()["content"], r.text  # the answer passes through unchanged
    time.sleep(2)  # the success hook runs after the answer
    assert kc.r.hgetall(f"kc:win:{a}:5h") == before  # used_pct and observed_ms unchanged


def test_7_58_unknown_usage_closes_to_others_owner_served(kc, fake):
    priya = kc.user("priya", "platform")
    owner = kc.user("ana", "platform")
    x = kc.account("X", owner, "platform", used_pct=0.0)
    _no_windows(kc, x)  # the usage poll failed: no snapshot
    y = kc.account("Y", kc.id("omar"), "platform", used_pct=50.0)
    assert _chat(kc.key(priya), kc.model).status_code == 200
    assert _upstream(fake) == [y]  # X stays closed to others
    fake.reset()
    kc.r.srem(f"kc:group:{kc.id('platform')}:accounts", y)
    assert _chat(kc.key(owner), kc.model).status_code == 200
    assert _upstream(fake) == [x]  # the owner is served


SHARE = """
import asyncio, sys, uuid
from keyconnect_api.accounts import service, store
from keyconnect_api.db.models import Account
async def main():
    deps = service.get()
    async with deps.sessions() as s, s.begin():
        a = await s.get(Account, uuid.UUID(sys.argv[1]))
        a.sharing_enabled = True
    await store.mirror(deps.redis, a, None)
asyncio.run(main())
"""

SNAPS = """
import asyncio, sys, uuid, json
from sqlalchemy import select
from keyconnect_api.accounts import service
from keyconnect_api.db.models import AccountCredential, QuotaSnapshot
async def main():
    deps = service.get()
    aid = uuid.UUID(sys.argv[1])
    async with deps.sessions() as s:
        n = len((await s.execute(select(QuotaSnapshot).where(QuotaSnapshot.account_id == aid))).scalars().all())
        c = await s.get(AccountCredential, aid)
        token = deps.ring.open_json(c.ciphertext, c.key_id)["access"]
    wins = await deps.redis.keys(f"kc:win:{aid}:*")
    print(json.dumps({"snapshots": n, "windows": len(wins), "token": token, "now": deps.now()}))
asyncio.run(main())
"""


def test_7_58_stalled_then_failing_usage_poll(ben, fo, clock):
    _, done = _login(ben, fo, f"acct-{uuid.uuid4().hex[:6]}")
    aid = done.json()["account_id"]
    # first answer after 35 s (the client gives up at 30 s), the next one a 500
    fo.post("/_control/script", json={"kind": "usage", "answers": [[500, {}], [500, {}]], "delay_s": 35})
    token = json.loads(_py(SNAPS, aid))["token"]

    def polls() -> list[dict]:
        return [c for c in fo.get("/_control/calls").json() if c["kind"] == "usage" and token in (c["auth"] or "")]

    _py(SHARE, aid)  # shared, percent plan, usage unknown -> polled on the next 5 s tick
    assert wait_until(lambda: len(polls()) == 1, timeout=20, interval=1)
    fo.post("/_control/script", json={"kind": "usage", "answers": [], "delay_s": 0})
    first = json.loads(_py(SNAPS, aid))["now"]
    time.sleep(36)  # the stalled call timed out
    s = json.loads(_py(SNAPS, aid))
    assert (s["snapshots"], s["windows"]) == (0, 0)
    assert len(polls()) == 1

    clock.advance(first + 14 * 60 - s["now"])  # 14 min after the first poll: no new poll
    time.sleep(12)
    assert len(polls()) == 1
    clock.advance(61)  # 15 min: polled again, answers 500
    assert wait_until(lambda: len(polls()) == 2, timeout=20, interval=1)
    time.sleep(3)
    s = json.loads(_py(SNAPS, aid))
    assert (s["snapshots"], s["windows"]) == (0, 0)
