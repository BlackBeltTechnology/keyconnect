"""L2 performance of the identity sync (WP-sync, tasks 5.53, 5.54, 5.56, 5.57).

Keys come from the key route handler in the api container (`test_sync_keys.route`); Keycloak changes go through
the admin REST API with the event listener on. Polling is every 1 s on both LiteLLM replicas (and both
keyconnect-api replicas for `/v1/models`). Several minutes in total.
"""

import os
import time
from collections.abc import Callable

import httpx
import pytest
import redis
from kcstack import LITELLM, REDIS_KC_PORT, wait_until
from test_sync_events import admin_client, mirror_group, new_group, new_user
from test_sync_keys import _member, route

API = {
    "a": f"http://127.0.0.1:{os.environ.get('KC_PORT_API', '18000')}",
    "b": f"http://127.0.0.1:{os.environ.get('KC_PORT_API_B', '18001')}",
}


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


def _responses(base: str, secret: str) -> int:
    r = httpx.post(
        f"{base}/v1/responses", headers={"Authorization": f"Bearer {secret}"}, json={"model": "kc-none", "input": "hi"}
    )
    return r.status_code


def _models(base: str, secret: str) -> int:
    return httpx.get(f"{base}/v1/models", headers={"Authorization": f"Bearer {secret}"}).status_code


def _until_401(probes: dict[str, Callable[[], int]], start: float, limit: float = 90) -> float:
    """Polls every probe each second until each has answered 401; returns the seconds since `start` of the last
    first-401 (inf, with the last statuses printed, when one never did)."""
    first: dict[str, float] = {}
    last: dict[str, int] = {}
    while time.monotonic() - start < limit:
        for name, probe in probes.items():
            if name not in first:
                last[name] = probe()
                if last[name] == 401:
                    first[name] = time.monotonic() - start
        if len(first) == len(probes):
            return max(first.values())
        time.sleep(1)
    print("no 401 from", {n: s for n, s in last.items() if n not in first})
    return float("inf")


def _key(uid: str, name: str) -> dict:
    created = route("create", uid, name)
    assert created["status"] == 200, created
    return created["body"]


def _litellm_probes(secret: str) -> dict[str, Callable[[], int]]:
    return {f"litellm-{r}": (lambda base=base: _responses(base, secret)) for r, base in LITELLM.items()}


def test_revoke_to_401_on_every_endpoint_within_60s(kc, rkc):
    """P301 (5.53): 20 trials; revoke a key while `/v1/responses` (both LiteLLM replicas) and `/v1/models` (both
    keyconnect-api replicas) are polled every 1 s -> max revoke -> 401 on all 4 endpoints <= 60 s, 20/20."""
    gid = new_group(kc, "perf-revoke")
    uid = _member(kc, rkc, "perf", gid)
    times = []
    for i in range(20):
        k = _key(uid, f"perf-{i}")
        probes = {
            **_litellm_probes(k["secret"]),
            **{f"api-{r}": (lambda base=base, s=k["secret"]: _models(base, s)) for r, base in API.items()},
        }
        assert all(p() != 401 for p in probes.values())
        start = time.monotonic()
        assert route("revoke", uid, k["id"])["status"] == 200
        times.append(_until_401(probes, start))
    assert max(times) <= 60, times


def test_fifty_group_moves_reach_redis_kc_within_10s(kc, rkc):
    """P302 (5.54): 50 sequential group moves via the Keycloak admin API -> each move in redis-kc <= 10 s."""
    g = [new_group(kc, "perf-a"), new_group(kc, "perf-b")]
    uid = new_user(kc, "perf-mover")
    kc.put(f"/users/{uid}/groups/{g[0]}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid) == ("one", g[0]), timeout=10)
    times = []
    for i in range(50):
        old, new = g[i % 2], g[(i + 1) % 2]
        start = time.monotonic()
        kc.delete(f"/users/{uid}/groups/{old}").raise_for_status()
        kc.put(f"/users/{uid}/groups/{new}").raise_for_status()
        ok = wait_until(lambda new=new: mirror_group(rkc, uid) == ("one", new), timeout=15, interval=0.1)
        times.append(time.monotonic() - start if ok else float("inf"))
    assert max(times) <= 10, times


def _suspend_trials(kc, rkc, change: Callable[[str, str], None], prefix: str, trials: int = 10) -> list[float]:
    gid, other = new_group(kc, f"{prefix}-a"), new_group(kc, f"{prefix}-b")
    times = []
    for i in range(trials):
        uid = _member(kc, rkc, prefix, gid)
        k = _key(uid, f"{prefix}-{i}")
        probes = _litellm_probes(k["secret"])
        assert all(p() != 401 for p in probes.values())
        start = time.monotonic()
        change(uid, other)
        times.append(_until_401(probes, start))
    return times


def test_second_group_blocks_keys_on_both_replicas_within_60s(kc, rkc):
    """P304 (5.56): 10 trials; user put in a 2nd group, both LiteLLM replicas polled -> 401 <= 60 s."""

    def second(uid: str, other: str) -> None:
        kc.put(f"/users/{uid}/groups/{other}").raise_for_status()

    times = _suspend_trials(kc, rkc, second, "p2g")
    assert max(times) <= 60, times


def test_disabled_user_keys_401_on_every_replica_within_60s(kc, rkc):
    """P305 (5.57): 10 trials; user disabled in Keycloak, both LiteLLM replicas polled -> 401 <= 60 s."""

    def disable(uid: str, _other: str) -> None:
        kc.put(f"/users/{uid}", json={"enabled": False}).raise_for_status()

    times = _suspend_trials(kc, rkc, disable, "pdis")
    assert max(times) <= 60, times
