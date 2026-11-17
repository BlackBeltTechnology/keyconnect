"""L2 exemplar: drives the real stack through Caddy, controls the fake provider, uses both replicas
and the test clock. Copy this shape: fixtures from conftest.py, one observable per assertion."""

import time

import httpx
from kcstack import LITELLM, PROXY, wait_until
from keyconnect_plugin import clock as kc_clock


def chat(base: str, key: str, model: str):
    return httpx.post(
        f"{base}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        timeout=30,
        json={"model": model, "messages": [{"role": "user", "content": "hi"}]},
    )


def test_proxy_health(stack):
    assert httpx.get(f"{PROXY}/healthz").status_code == 200


def test_fake_provider_answers_through_caddy(fake, fake_deployment, master_key):
    r = chat(PROXY, master_key, fake_deployment)
    assert r.status_code == 200, r.text
    assert r.json()["choices"][0]["message"]["content"] == "fake answer"
    assert fake.requests()[-1]["body"]["messages"][0]["content"] == "hi"


def test_fake_provider_status_and_delay(fake, fake_deployment, master_key):
    fake.set(fake_deployment, status=429, headers={"retry-after": "7"}, times=1)
    assert chat(PROXY, master_key, fake_deployment).status_code == 429
    fake.set(fake_deployment, delay_ms=400)
    started = time.monotonic()
    assert chat(PROXY, master_key, fake_deployment).status_code == 200
    assert time.monotonic() - started >= 0.4


def test_second_replica_sees_the_deployment(fake, fake_deployment, master_key):
    def served_by_b():
        return chat(LITELLM["b"], master_key, fake_deployment).status_code == 200

    assert wait_until(served_by_b, timeout=60, interval=2)


def test_clock_offset_reaches_kc_code(clock, monkeypatch):
    monkeypatch.setenv("KEYCONNECT_TEST_CLOCK", "1")
    clock.advance(3600)
    assert kc_clock.now(clock.r) - time.time() >= 3599
