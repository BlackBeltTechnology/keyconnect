"""L2: routing reads only redis-kc (quota "Routing reads only redis-kc"; gateway-runtime "Degraded mode for shared
sources", "No synchronous refresh on the request path"): keyconnect-api paused or stopped does not change routing
or gating, and an expired account's refresh is only asked for, never awaited."""

import subprocess
import time

import httpx
from kcstack import COMPOSE, LITELLM, ROOT, wait_until

URL = LITELLM["a"]


def responses(key: str, model: str) -> httpx.Response:
    return httpx.post(
        f"{URL}/v1/responses",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "input": "hi"},
        timeout=60,
    )


def compose(*args: str) -> None:
    subprocess.run([*COMPOSE, *args], cwd=ROOT, check=True, capture_output=True, timeout=180)


def upstream(fake) -> list[str]:
    return [r["body"]["model"] for r in fake.requests()]


def test_routing_never_needs_keyconnect_api(kc, fake):
    # 7.61 (X212): keyconnect-api paused, then stopped -> 100 /v1 requests each phase routed and gated as usual
    # (each settles in the ledger); the routing path has no keyconnect-api call to make
    ben = kc.user("ben", "platform")
    a = kc.account("A", kc.id("ana"), "platform", used_pct=1.0)
    key = kc.key(ben)

    def phase() -> list[int]:
        return [responses(key, kc.model).status_code for _ in range(100)]

    try:
        compose("pause", "keyconnect-api")
        assert phase() == [200] * 100
        compose("unpause", "keyconnect-api")
        compose("stop", "keyconnect-api")
        assert phase() == [200] * 100
    finally:
        if _paused():
            compose("unpause", "keyconnect-api")
        compose("start", "keyconnect-api")
    assert set(upstream(fake)) == {a} and len(fake.requests()) == 200
    assert wait_until(lambda: kc.r.zcard(f"kc:spend:{a}") == 200, timeout=20, interval=0.5)


def _paused() -> bool:
    p = subprocess.run(
        [*COMPOSE, "ps", "--status", "paused", "-q", "keyconnect-api"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return bool(p.stdout.strip())


def _signals(kc, account: str, since_ms: int) -> list[str]:
    entries = kc.r.xrange("kc:stream:signals", min=f"{since_ms}-0")
    return [f["kind"] for _, f in entries if f.get("account_id") == account]


def _expired_and_spare(kc):
    """Ben's own A has a token that expired 2 min ago (cheapest otherwise); Kenji's same-family B has room."""
    ben = kc.user("ben", "platform")
    a = kc.account("A", ben, "platform", used_pct=1.0, token_expires_ms=kc.now_ms() - 120_000)
    b = kc.account("B", kc.id("kenji"), "platform", used_pct=20.0)
    return ben, a, b


def test_api_down_with_a_refresh_pending_routes_to_the_same_family(kc, fake):
    # 3.81 (X104): keyconnect-api stopped, A's refresh cannot run -> Ben's request goes to B at once; Priya's gift
    # still serves her
    ben, a, b = _expired_and_spare(kc)
    priya = kc.user("priya", "platform")
    g = kc.account("G", kc.id("lee"), "platform", used_pct=0.0, sharing="0")
    gift = kc.gift("gift", g, kc.id("lee"), priya)
    kc.r.rpush(f"kc:queue:{priya}", f"gift:{gift}", "spare")
    kc._redis_keys.add(f"kc:queue:{priya}")
    ben_key, priya_key = kc.key(ben), kc.key(priya)
    since = kc.now_ms() - 1000
    try:
        compose("stop", "keyconnect-api")
        t0 = time.monotonic()
        r = responses(ben_key, kc.model)
        took = time.monotonic() - t0
        assert r.status_code == 200, r.text
        assert responses(priya_key, kc.model).status_code == 200
    finally:
        compose("start", "keyconnect-api")
    assert took < 10, took
    assert upstream(fake) == [b, g]
    assert "refresh" in _signals(kc, a, since)


def test_stalled_refresh_never_holds_the_request(kc, fake):
    # 3.82 (X105): keyconnect-api frozen (its refresh stalls); A's token expired 2 min ago -> B answers while A's
    # refresh ask waits unprocessed on the signal stream; A gets 0 calls
    ben, a, b = _expired_and_spare(kc)
    key = kc.key(ben)
    since = kc.now_ms() - 1000
    try:
        compose("pause", "keyconnect-api")
        t0 = time.monotonic()
        r = responses(key, kc.model)
        took = time.monotonic() - t0
    finally:
        compose("unpause", "keyconnect-api")
    assert r.status_code == 200, r.text
    assert took < 10, took
    assert upstream(fake) == [b]
    assert "refresh" in _signals(kc, a, since)
