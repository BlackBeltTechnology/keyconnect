"""L2: default request limits of every personal API key (identity "Every API key has default request limits":
`rpm_limit` 120, `max_parallel_requests` 8) enforced by LiteLLM. WP-sync, tasks 5.43 (and 3.34), 5.44.

The key comes from the key route handler (`test_sync_tenancy.key`); the account is a KcWorld account on the
fake provider in the member's real group (`test_sync_scope.routable`).
"""

import threading
import time

import httpx
import pytest
import redis
from kcstack import LITELLM, REDIS_KC_PORT, wait_until
from test_sharing_api import people
from test_sync_events import admin_client, full_sync, new_group
from test_sync_scope import routable  # noqa: F401 (fixture)
from test_sync_tenancy import key


@pytest.fixture(scope="module")
def kca(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


def chat(secret: str, model: str, **kw) -> httpx.Response:
    return httpx.post(
        f"{LITELLM['a']}/v1/chat/completions",
        headers={"Authorization": f"Bearer {secret}"},
        json={"model": model, "messages": [{"role": "user", "content": "hi"}], **kw},
        timeout=60,
    )


@pytest.fixture
def member(kca, kc, routable):  # noqa: F811
    gid = new_group(kca, "limits")
    full_sync()
    ana = people(kca, gid, "Ana")[0]
    return key(ana), routable("L", ana.id, gid)


def test_default_rpm_120_is_litellms_429(member, kc, rkc):
    """E328 (5.43) / E138 (3.34): 120 requests within 50 s pass; the 121st at 55 s is LiteLLM's 429; the 122nd at 61 s
    passes; 0 ledger cooldowns."""
    secret, aid = member
    t0 = time.monotonic()
    codes = [chat(secret, kc.model).status_code for _ in range(120)]
    assert time.monotonic() - t0 < 50
    assert 429 not in codes, codes
    time.sleep(max(0.0, t0 + 55 - time.monotonic()))
    limited = chat(secret, kc.model)
    assert limited.status_code == 429, limited.text
    assert limited.headers.get("x-keyconnect-origin") != "gateway" and "keyconnect_" not in limited.text
    time.sleep(max(0.0, t0 + 61 - time.monotonic()))
    assert chat(secret, kc.model).status_code != 429
    assert not rkc.exists(f"kc:cool:{aid}")


def test_default_8_parallel_ninth_refused_before_routing(member, kc, fake, rkc):
    """E329 (5.44): 8 streams held 10 s are accepted; a 9th is 429 before routing (8 upstream calls, 8
    reservations); after 1 completes a 10th is accepted."""
    secret, aid = member
    fake.set(aid, delay_ms=10_000, times=8)
    results: list[int] = []

    def held() -> None:
        results.append(chat(secret, kc.model, stream=True).status_code)

    threads = [threading.Thread(target=held) for _ in range(8)]
    for t in threads:
        t.start()
    assert wait_until(lambda: len(fake.requests()) == 8, timeout=15)
    assert rkc.hlen(f"kc:acct:{aid}:resv") == 8
    ninth = chat(secret, kc.model, stream=True)
    assert ninth.status_code == 429, ninth.text
    assert len(fake.requests()) == 8
    assert wait_until(lambda: len(results) >= 1, timeout=30)
    assert chat(secret, kc.model, stream=True).status_code == 200
    for t in threads:
        t.join()
    assert results == [200] * 8
