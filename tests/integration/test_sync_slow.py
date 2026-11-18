"""L2 performance over the 5-minute reconcile / full-sync loop (WP-sync, tasks 5.51, 5.52, 5.55). Opt-in:
`KC_PERF=1` (each test runs 10-35 minutes against the api's own `run_forever` loop, nothing is triggered by hand).
Run the three in separate processes to overlap them.
"""

import json
import os
import random
import subprocess
import time

import httpx
import pytest
import redis
from kcstack import COMPOSE, REDIS_KC_PORT, ROOT, wait_until
from test_sync_admin import AUDIT
from test_sync_events import admin_client, mirror_group, new_group, new_user
from test_sync_keys import _member, _py, route

pytestmark = pytest.mark.skipif(os.environ.get("KC_PERF") != "1", reason="KC_PERF=1: 10-35 minute loop tests")
LOOP_S = 300


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


def _started(service: str) -> str:
    cid = subprocess.run([*COMPOSE, "ps", "-q", service], cwd=ROOT, capture_output=True, text=True, check=True)
    out = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.StartedAt}}", cid.stdout.strip()],
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


def test_admin_rpm_edits_restored_within_one_loop(kc, rkc, litellm_admin):
    """P106 (5.51): admin raises a key's RPM 120 -> 500 at 10 random offsets -> each back to 120 <= 300 s,
    1 audit event per edit."""
    uid = _member(kc, rkc, "perf-rpm", new_group(kc, "perf-rpm"))
    created = route("create", uid, "laptop")["body"]
    secret = created["secret"]

    def rpm() -> int | None:
        r = litellm_admin["a"].get("/key/info", params={"key": secret})
        if r.status_code != 200:  # a transient LiteLLM error: not yet
            print("key/info", r.status_code, r.text[:200])
            return None
        return int(r.json()["info"]["rpm_limit"])

    assert rpm() == 120
    times = []
    for i in range(10):
        time.sleep(random.uniform(0, 60))
        litellm_admin["a"].post("/key/update", json={"key": secret, "rpm_limit": 500}).raise_for_status()
        start = time.monotonic()
        ok = wait_until(lambda: rpm() == 120, timeout=LOOP_S + 30, interval=2)
        times.append(time.monotonic() - start if ok else float("inf"))
        print("edit", i, times[-1])
        assert len(json.loads(_py(AUDIT, created["id"], "reconcile.restore"))["actors"]) == i + 1
    assert max(times) <= LOOP_S, times


def test_sharing_rule_changes_apply_without_restarts(kc, rkc):
    """P107 (5.52): `askExpiryDays` changed 5 times on a group -> each applied (redis-kc rules) <= 300 s; LiteLLM
    and keyconnect-api start times unchanged."""
    gid = new_group(kc, "perf-rules")
    before = {s: _started(s) for s in ("litellm", "litellm-b", "keyconnect-api")}
    times = []
    for days in (3, 9, 4, 12, 6):
        g = kc.get(f"/groups/{gid}").json()
        g["attributes"] = {**(g.get("attributes") or {}), "keyconnect.sharing": [json.dumps({"askExpiryDays": days})]}
        kc.put(f"/groups/{gid}", json=g).raise_for_status()
        start = time.monotonic()

        def applied(days: int = days) -> bool:
            return (json.loads(rkc.get(f"kc:group:{gid}:rules") or "{}")).get("askExpiryDays") == days

        ok = wait_until(applied, timeout=LOOP_S + 30, interval=1)
        times.append(time.monotonic() - start if ok else float("inf"))
        time.sleep(random.uniform(0, 30))
    assert max(times) <= LOOP_S, times
    assert {s: _started(s) for s in before} == before


def test_moves_without_the_event_listener_apply_within_five_minutes(kc, rkc):
    """P303 (5.55): the `keyconnect-events` listener removed; 20 group moves at random offsets over 30 min ->
    each applied in redis-kc <= 5 min by the full-sync backstop, 20/20."""
    g1, g2 = new_group(kc, "perf-nolisten-a"), new_group(kc, "perf-nolisten-b")
    users = [new_user(kc, "perf-nolisten") for _ in range(20)]
    for uid in users:
        kc.put(f"/users/{uid}/groups/{g1}").raise_for_status()
    assert wait_until(lambda: all(mirror_group(rkc, u) == ("one", g1) for u in users), timeout=30)
    cfg = kc.get("/events/config").json()
    listeners = cfg["eventsListeners"]
    kc.put("/events/config", json={**cfg, "eventsListeners": [x for x in listeners if x != "keyconnect-events"]})
    try:
        t0 = time.monotonic()
        offsets = sorted(random.uniform(0, 30 * 60) for _ in users)
        moved: dict[str, float] = {}
        applied: dict[str, float] = {}
        while len(applied) < len(users) and time.monotonic() - t0 < 30 * 60 + LOOP_S + 60:
            now = time.monotonic() - t0
            for uid, at in zip(users, offsets, strict=True):
                if uid not in moved and now >= at:
                    kc.delete(f"/users/{uid}/groups/{g1}").raise_for_status()
                    kc.put(f"/users/{uid}/groups/{g2}").raise_for_status()
                    moved[uid] = time.monotonic()
            for uid in moved.keys() - applied.keys():
                if mirror_group(rkc, uid) == ("one", g2):
                    applied[uid] = time.monotonic() - moved[uid]
            time.sleep(2)
    finally:
        kc.put("/events/config", json={**kc.get("/events/config").json(), "eventsListeners": listeners})
    assert len(applied) == 20 and max(applied.values()) <= LOOP_S, applied
