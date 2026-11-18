"""L2: routing reads only redis-kc (quota "Routing reads only redis-kc"): keyconnect-api paused or stopped does
not change routing or gating."""

import subprocess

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
