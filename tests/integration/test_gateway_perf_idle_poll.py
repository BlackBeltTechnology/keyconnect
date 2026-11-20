# ruff: noqa: F811  (pytest fixtures imported from test_accounts_logins / test_websec_bff are parameters here)
"""WP-gateway L2 performance P203 (7.54): quota "Usage endpoints polled every 15 minutes" (waited-for path).

Ben's shared Claude account (accounts overlay, `accounts_compose.yaml`, fake OAuth provider) has unknown usage: its
usage endpoint keeps failing, so it stays closed to others. Priya, in Ben's group, sends 12 requests a minute that
skip it (they ask for a refresh each time). Over 2 h on the test clock (one test-clock minute per >= 6 s of real
time, so the 5 s accounts tick sees every minute): at most 9 usage-endpoint calls, consecutive calls >= 15 min apart.
Runs only with `KC_PERF_LONG=1` (about 15 minutes); needs the accounts overlay (skips without it).
"""

import concurrent.futures
import itertools
import os
import time
import uuid

import httpx
import pytest
from kcstack import LITELLM, wait_until
from test_accounts_logins import _login, _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_accounts_quota import SHARE
from test_websec_bff import user  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(os.environ.get("KC_PERF_LONG") != "1", reason="long perf run: KC_PERF_LONG=1")
MINUTES = 120
PER_MINUTE = 12


def test_p203_idle_account_polled_every_15_min_while_others_wait(ben, fo, user, kc, clock):
    _, done = _login(ben, fo, f"acct-{uuid.uuid4().hex[:6]}")
    aid = done.json()["account_id"]
    fo.post("/_control/script", json={"kind": "usage", "answers": [[500, {}]] * 40, "delay_s": 0})

    def polls() -> list[dict]:
        return [c for c in fo.get("/_control/calls", params={"raw": 1}).json() if c["kind"] == "usage"]

    _py(SHARE, aid)  # shared, percent plan, usage unknown: closed to others, polled on the next 5 s tick
    assert wait_until(lambda: len(polls()) == 1, timeout=30, interval=1)
    models = sorted(kc.r.smembers(f"kc:acct:{aid}:models"))
    assert models, "account not mirrored into redis-kc"
    priya = kc.id("priya")
    kc._hset(f"kc:user:{priya}", {"group_id": user["group"][0], "group_state": "one", "enabled": "1"})
    key = kc.key(priya)
    offsets: list[tuple[float, float]] = [(time.time(), clock.offset_ms() / 1000)]
    codes: dict[int, int] = {}

    def send(c: httpx.Client, minute: int, i: int) -> int:
        body = {"model": models[0], "messages": [{"role": "user", "content": f"p203 {minute} {i}"}]}
        return c.post("/v1/chat/completions", json=body).status_code

    with (
        httpx.Client(base_url=LITELLM["a"], headers={"Authorization": f"Bearer {key}"}, timeout=60) as c,
        concurrent.futures.ThreadPoolExecutor(PER_MINUTE) as pool,
    ):
        for minute in range(MINUTES):
            t0 = time.monotonic()
            for code in pool.map(lambda i, m=minute: send(c, m, i), range(PER_MINUTE)):
                codes[code] = codes.get(code, 0) + 1
            if minute % 5 == 4:  # WP-sync's reconcile blocks KcWorld keys every 5 minutes (real time)
                kc.admin.post("/key/unblock", json={"key": key})
            time.sleep(max(0.0, 6.0 - (time.monotonic() - t0)))
            clock.advance(60 - (time.monotonic() - t0))  # one test-clock minute per iteration (real time counts too)
            offsets.append((time.time(), clock.offset_ms() / 1000))
    time.sleep(8)

    def test_time(t: float) -> float:
        return t + max((o for real, o in offsets if real <= t), default=offsets[0][1])

    every = sorted(test_time(p["t"]) for p in polls())
    at = [t for t in every if t <= every[0] + MINUTES * 60 + 30]  # the 2 h window from the first poll
    gaps = [round((b - a) / 60, 1) for a, b in itertools.pairwise(at)]
    print(f"P203 codes {codes}; {len(at)} usage calls, gaps (min) {gaps}")
    assert 8 <= len(at) <= 9, (len(at), gaps)  # polled while Priya waits, never more than every 15 min
    assert all(g >= 14.9 for g in gaps), gaps
    assert 200 not in codes  # Priya was never served by the closed account
