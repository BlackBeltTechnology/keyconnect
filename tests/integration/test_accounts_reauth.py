# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""WP-accounts L2: provider 401s and expired tokens reach keyconnect-api over the signal stream
(`gateway/signals.py` -> `accounts.signals`) and refresh in the background; nobody is asked to sign in again
while the grant still works (subscription-accounts "Sign in again only on a revoked grant", "Access token refresh
timing"). Accounts overlay (`accounts_compose.yaml`): Claude logins on fake-oauth, answers from the fake provider.
Real time: the plugin's refresh-ask throttle is a redis-kc `SET NX EX 60`.

Tasks 3.37, 6.23, 6.40, 6.46.
"""

import asyncio
import itertools
import os
import subprocess
import time

import httpx
import pytest
import redis
from kcstack import LITELLM, REDIS_KC_PORT, ROOT, wait_until
from test_accounts_identity import priya  # noqa: F401  (fixture)
from test_accounts_logins import COMPOSE_A, _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_accounts_refresh import _claude, _state
from test_accounts_routing import TOKEN, _on, _send, keys  # noqa: F401  (fixture)
from test_websec_bff import user  # noqa: F401  (fixture)

MODEL = "claude-sonnet-4-5"  # upstream model id the fake provider sees
# The provider 401 should reach the client (6.23, gateway-runtime "Refresh rate limit"); today the gateway retry
# finds no other account and answers 429 keyconnect_no_room (WP-gateway, see test_6_23_401_reaches_the_client).
REJECTED = (401, 429)
HI = {"role": "user", "content": "hi"}
IN_FLIGHT = 100  # P205 client cap: one dev machine cannot push 100 req/s through both replicas (build log)

SNAPSHOT = """
import asyncio, sys, uuid
from keyconnect_api.accounts import quota, service
from keyconnect_plugin.quota_headers import WindowReading
async def main():
    deps = service.get()
    now = deps.now()
    await quota.record(deps, uuid.UUID(sys.argv[1]), [
        WindowReading("5h", 5.0, int((now + 3600) * 1000), 18000),
        WindowReading("7d", 5.0, int((now + 86400) * 1000), 604800)], "endpoint")
asyncio.run(main())
"""


@pytest.fixture
def r():
    c = redis.Redis(port=REDIS_KC_PORT, decode_responses=True)
    yield c
    c.close()


@pytest.fixture
def unauthorized(fake):
    fake.reset()
    fake.set(MODEL, status=401, body={"type": "error", "error": {"type": "authentication_error", "message": "x"}})
    yield
    fake.reset()


def _refreshes(fo, since: float) -> list[float]:
    calls = fo.get("/_control/calls", params={"raw": 1}).json()
    return [c["t"] for c in calls if c["kind"] == "refresh" and c["t"] >= since]


def _settle_ask(r, aid: str) -> float:
    """Wall time at which the plugin's 60 s refresh-ask throttle for `aid` ends."""
    ttl = r.pttl(f"kc:refreshreq:{aid}")
    assert ttl > 0, "no refresh ask recorded"
    return time.time() + ttl / 1000


def test_6_23_refresh_once_per_60_s_on_401s(ben, fo, keys, unauthorized, r):
    aid = _claude(ben, fo)
    key = keys(ben.uid)
    t0 = time.time()
    assert _send(key).status_code in REJECTED  # 10:00:00, asks for a refresh
    assert wait_until(lambda: len(_refreshes(fo, t0)) == 1, timeout=20)
    ends = _settle_ask(r, aid)
    time.sleep(max(0.0, ends - 1.0 - time.time()))
    assert _send(key).status_code in REJECTED  # 10:00:59: no refresh
    time.sleep(max(0.0, ends + 0.3 - time.time()))
    assert _send(key).status_code in REJECTED  # 10:01:00: a refresh starts
    assert wait_until(lambda: len(_refreshes(fo, t0)) == 2, timeout=20)
    _send(key)  # 10:01:01: no refresh
    time.sleep(3)
    assert len(_refreshes(fo, t0)) == 2
    assert _state(aid)["status"] == "active"


@pytest.mark.xfail(
    strict=True, reason="WP-gateway: a provider 401 whose retry finds no other account answers 429 keyconnect_no_room"
)
def test_6_23_401_reaches_the_client(ben, fo, keys, unauthorized, r):
    _claude(ben, fo)
    key = keys(ben.uid)
    _send(key)  # asks for a refresh
    res = _send(key)  # within 60 s: no refresh, the provider's 401 goes to the client
    assert res.status_code == 401, res.text


def test_6_40_401_storm_refreshes_at_most_once_a_minute(ben, fo, keys, unauthorized):
    """P205: 100 requests/s answered 401 for 3 min: refresh calls <= 4 (<= 1 per 60 s), never "needs login"."""
    aid = _claude(ben, fo)
    key = keys(ben.uid)
    t0 = time.time()
    duration, rate = float(os.environ.get("KC_P205_S", "180")), 100
    sent = 0
    statuses: dict[object, int] = {}

    async def storm() -> None:
        nonlocal sent
        limits = httpx.Limits(max_connections=IN_FLIGHT)

        async def one(c: httpx.AsyncClient, base: str) -> None:
            try:
                res = await c.post(
                    f"{base}/v1/messages",
                    headers={"Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01"},
                    json={"model": f"anthropic/{MODEL}", "max_tokens": 8, "messages": [HI]},
                )
                k: object = res.status_code
            except httpx.HTTPError as e:
                k = type(e).__name__
            statuses[k] = statuses.get(k, 0) + 1

        async with httpx.AsyncClient(timeout=30, limits=limits) as c:
            pending: set[asyncio.Task] = set()
            start = time.monotonic()
            while (elapsed := time.monotonic() - start) < duration:
                for i in range(int(elapsed * rate) - sent):
                    if len(pending) >= IN_FLIGHT:  # the gateway is saturated: shed instead of queueing
                        statuses["shed"] = statuses.get("shed", 0) + 1
                        continue
                    base = LITELLM["a" if (sent + i) % 2 else "b"]
                    pending.add(asyncio.create_task(one(c, base)))
                sent = int(elapsed * rate)
                pending = {t for t in pending if not t.done()}
                await asyncio.sleep(0.01)
            await asyncio.gather(*pending, return_exceptions=True)

    asyncio.run(storm())
    refreshes = sorted(_refreshes(fo, t0))
    print("P205", sent, statuses, [round(t - t0, 1) for t in refreshes])
    answered = sum(n for k, n in statuses.items() if isinstance(k, int))
    assert answered >= duration  # at least 1 answer/s reached the client while the storm ran
    assert 1 <= len(refreshes) <= 4, refreshes
    # the plugin throttles the ASK to one per 60 s; the provider call follows each ask after stream + refresh latency
    assert all(b - a >= 55 for a, b in itertools.pairwise(refreshes)), refreshes
    assert _state(aid)["status"] == "active"


def test_6_46_expired_token_served_by_next_item_without_waiting(ben, priya, fo, keys, fake, r):
    """X204: Priya's own account (queue item 1) has an expired token and the token endpoint takes 5 s: her
    request is served by item 2 (Ben's shared account) in < 5 s; after the refresh, item 1 serves again."""
    fake.reset()
    own = _claude(priya, fo)
    spare = _claude(ben, fo)
    put = ben.put(f"/api/app/accounts/{spare}/sharing", json={"sharing_enabled": True, "limit_pct": 80})
    assert put.status_code == 200, put.text
    _py(SNAPSHOT, spare)
    own_token = _py(TOKEN, own).strip()
    spare_token = _py(TOKEN, spare).strip()
    key = keys(priya.uid)
    assert wait_until(lambda: _send(key).status_code == 200 and len(_on(fake, own_token)) >= 1, timeout=30)
    fo.post("/_control/script", json={"kind": "refresh", "answers": [], "delay_s": 5})
    r.hset(f"kc:acct:{own}", "token_expires_ms", "1")
    t0 = time.time()
    before = len(_on(fake, spare_token))
    started = time.monotonic()
    res = _send(key)
    took = time.monotonic() - started
    assert res.status_code == 200, res.text
    assert len(_on(fake, spare_token)) == before + 1, len(_on(fake, own_token))
    assert took < 5
    assert wait_until(lambda: len(_refreshes(fo, t0)) >= 1, timeout=20)
    assert wait_until(lambda: _state(own)["secret"]["access"] != own_token, timeout=30)
    new_token = _state(own)["secret"]["access"]
    assert wait_until(lambda: _send(key).status_code == 200 and len(_on(fake, new_token)) >= 1, timeout=30)


def _ips(service: str) -> set[str]:
    cid = subprocess.run(
        [*COMPOSE_A, "ps", "-q", service], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    fmt = "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}"
    out = subprocess.run(["docker", "inspect", "-f", fmt, *cid], capture_output=True, text=True, check=True).stdout
    return set(out.split())


def test_3_37_tokens_come_from_keyconnect_api_only(ben, fo, keys, fake):
    """E141: a Claude deployment whose token is 1 min from expiry; 5 requests: the token endpoint gets 0 calls
    from the LiteLLM containers; the refresh comes from keyconnect-api."""
    fake.reset()
    fo.post("/_control/script", json={"kind": "token", "answers": [], "expires_in": 70})
    try:
        aid = _claude(ben, fo)
    finally:
        fo.post("/_control/script", json={"kind": "token", "answers": [], "expires_in": 28800})
    t0 = time.time()
    key = keys(ben.uid)
    time.sleep(10)  # 1 min from expiry: LiteLLM still holds a valid token
    assert _send(key).status_code == 200
    time.sleep(62)  # expired: the gateway skips the account and asks keyconnect-api for a refresh
    for _ in range(4):
        _send(key)
    assert wait_until(lambda: len(_refreshes(fo, t0)) >= 1, timeout=60)
    calls = [c for c in fo.get("/_control/calls", params={"raw": 1}).json() if c["t"] >= t0]
    litellm = _ips("litellm") | _ips("litellm-b")
    assert litellm and not [c for c in calls if c["client"] in litellm]
    api = _ips("keyconnect-api")
    assert {c["client"] for c in calls if c["kind"] == "refresh"} <= api
    assert _state(aid)["status"] == "active"
