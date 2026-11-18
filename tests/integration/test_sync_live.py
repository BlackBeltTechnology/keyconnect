"""L2: LiteLLM state changes only through its management API, live, on the running replicas (gateway-runtime).

WP-sync, tasks 3.35 (E139: a deployment added while 20 streams are in flight) and 3.85 (X110: replica 2 paused
around a key revoke).
"""

import subprocess
import threading
import time

import httpx
import pytest
import redis
from kcstack import COMPOSE, LITELLM, REDIS_KC_PORT, ROOT, wait_until
from test_sync_events import admin_client, full_sync, new_group
from test_sync_keys import _member, models_status, route

# `kc` here is the KcWorld fixture (kcfixtures); the Keycloak admin client is `kca`.


@pytest.fixture(scope="module")
def kca(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


@pytest.fixture(scope="module")
def platform(kca) -> str:
    gid = new_group(kca, "live-platform")
    full_sync()  # team exists before the first key
    return gid


def _container(service: str) -> str:
    p = subprocess.run([*COMPOSE, "ps", "-q", service], cwd=ROOT, capture_output=True, text=True, check=True)
    return p.stdout.strip().splitlines()[0]


def _started(cid: str) -> str:
    return subprocess.run(
        ["docker", "inspect", "-f", "{{.State.StartedAt}}", cid], capture_output=True, text=True, check=True
    ).stdout.strip()


def _stream(key: str, model: str, text: str) -> tuple[int, str]:
    with httpx.stream(
        "POST",
        f"{LITELLM['a']}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "stream": True, "messages": [{"role": "user", "content": text}]},
        timeout=120,
    ) as r:
        return r.status_code, r.read().decode()


def test_new_deployment_while_20_streams_run(kc, fake):
    """E139 (3.35): 20 streams in flight; `/model/new` for account Z -> LiteLLM not restarted, all 20 streams
    complete, and the next request for Z's model routes to Z."""
    ana = kc.user("ana", "platform")
    a = kc.account("A", ana, "platform", plan="unlimited")
    fake.set(a, delay_ms=8000)
    key = kc.key(ana)
    cids = {s: _container(s) for s in ("litellm", "litellm-b")}
    started = {s: _started(c) for s, c in cids.items()}
    out: list = [None] * 20

    def run(i: int) -> None:
        out[i] = _stream(key, kc.model, f"conversation {i}")

    ts = [threading.Thread(target=run, args=(i,)) for i in range(20)]
    for t in ts:
        t.start()
    assert wait_until(lambda: len(fake.requests()) >= 20, timeout=30, interval=0.2)  # all 20 upstream, in flight
    z = kc.account("Z", kc.id("zoe"), "platform", plan="unlimited")  # the management API call keyconnect-api makes
    for t in ts:
        t.join()
    assert [o[0] for o in out] == [200] * 20, [o for o in out if o[0] != 200][:2]
    assert all("[DONE]" in o[1] for o in out)
    assert {s: _started(c) for s, c in cids.items()} == started  # no restart
    kc.cool(a, 600)  # A out of the way: the next request can only go to Z
    fake.reset()
    r = httpx.post(
        f"{LITELLM['a']}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": kc.model, "messages": [{"role": "user", "content": "next"}]},
        timeout=60,
    )
    assert r.status_code == 200, r.text
    assert [q["body"]["model"] for q in fake.requests()] == [z]


@pytest.fixture
def paused_b():
    cid = _container("litellm-b")
    yield cid
    subprocess.run(["docker", "unpause", cid], capture_output=True, check=False)


def test_paused_replica_rejects_the_revoked_key_within_60s(kca, rkc, platform, paused_b):
    """X110 (3.85): replica 2 `docker pause`d for 30 s around the revoke -> after unpause it answers 401 for that
    key <= 60 s after the revoke."""
    uid = _member(kca, rkc, "ben", platform)
    created = route("create", uid, "laptop")["body"]
    secret = created["secret"]
    assert models_status(secret, "a") == 200 and models_status(secret, "b") == 200  # cached on both
    subprocess.run(["docker", "pause", paused_b], check=True, capture_output=True)
    paused_at = time.monotonic()
    time.sleep(5)
    revoked: dict = {}

    def revoke() -> None:  # the api may reach the paused replica through the `litellm` alias: it waits for it
        revoked["at"] = time.monotonic()
        revoked["r"] = route("revoke", uid, created["id"])

    t = threading.Thread(target=revoke)
    t.start()
    time.sleep(max(0.0, 30 - (time.monotonic() - paused_at)))
    subprocess.run(["docker", "unpause", paused_b], check=True, capture_output=True)
    t.join()
    assert revoked["r"]["status"] == 200, revoked["r"]
    assert wait_until(lambda: models_status(secret, "b") == 401, timeout=60, interval=0.5)
    assert time.monotonic() - revoked["at"] <= 60
    assert models_status(secret, "a") == 401
