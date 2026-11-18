"""L2: gateway retry, error origin and the one routing locus (gateway-runtime "Gateway retry only with strategy
re-invocation", "Error origin decides cooldowns", "One routing locus"; quota "One reservation per request and
account"). Real LiteLLM with the KeyConnect plugin; the fake provider plays the accounts.
"""

import threading
import time

import httpx
import pytest
from kcstack import LITELLM, wait_until

URL = LITELLM["a"]


def post(path: str, key: str, body: dict) -> httpx.Response:
    return httpx.post(f"{URL}{path}", headers={"Authorization": f"Bearer {key}"}, json=body, timeout=60)


def chat(key: str, model: str) -> httpx.Response:
    return post("/v1/chat/completions", key, {"model": model, "messages": [{"role": "user", "content": "hi"}]})


def upstream(fake) -> list[str]:
    return [r["body"]["model"] for r in fake.requests()]


def cooled(kc, *accounts: str) -> list[str]:
    return [a for a in accounts if int(kc.r.hget(f"kc:cool:{a}", "until_ms") or 0) > kc.now_ms()]


def two_accounts(kc):
    ben = kc.user("ben", "platform")
    a = kc.account("A", kc.id("ana"), "platform", used_pct=5.0)
    b = kc.account("B", kc.id("kenji"), "platform", used_pct=20.0)
    return ben, a, b


def test_deployment_id_of_another_group_gets_no_call(kc, fake):
    # 3.12 (E106): Ben names the LiteLLM deployment id of Cara's research account on /v1/responses
    ben = kc.user("ben", "platform")
    kc.account("P", kc.id("ana"), "platform")
    r_acct = kc.account("R", kc.id("cara"), "research")
    r = post("/v1/responses", kc.key(ben), {"model": f"dep-{r_acct}", "input": "hi"})
    assert r.status_code >= 400, r.text
    assert r.headers.get("x-keyconnect-origin") == "gateway"
    assert r_acct not in upstream(fake)


@pytest.mark.parametrize(
    ("status", "calls"),
    [(400, 1), (403, 1), (429, 2), (500, 2), (503, 2)],
)
def test_retry_only_for_retryable_statuses(kc, fake, status, calls):
    # 3.22 (E108): A fails before the first byte, B (next in line) answers 200
    ben, a, b = two_accounts(kc)
    fake.set(a, status=status)
    r = chat(kc.key(ben), kc.model)
    assert upstream(fake) == [a, b][:calls]
    if calls == 1:
        assert r.status_code == status, r.text
    else:
        assert r.status_code == 200, r.text


def test_retry_failing_too_returns_the_second_error(kc, fake):
    # 3.22 (E108): B also returns 500 -> client gets B's 500, 2 calls in total
    ben, a, b = two_accounts(kc)
    fake.set(a, status=500)
    fake.set(b, status=500)
    r = chat(kc.key(ben), kc.model)
    assert r.status_code == 500, r.text
    assert r.headers.get("x-keyconnect-origin") != "gateway"
    assert upstream(fake) == [a, b]


def test_one_reservation_per_request_after_failover(kc, fake):
    # 7.64 (X229): A answers 500 before the first byte, the strategy runs again and picks B
    ben, a, b = two_accounts(kc)
    fake.set(a, status=500)
    fake.set(b, delay_ms=2500)
    out: dict = {}
    t = threading.Thread(target=lambda: out.setdefault("r", chat(kc.key(ben), kc.model)))
    t.start()
    assert wait_until(lambda: kc.r.hlen(f"kc:acct:{b}:resv") == 1, timeout=10, interval=0.05)
    (rid_b,) = kc.r.hkeys(f"kc:acct:{b}:resv")
    assert kc.r.hlen(f"kc:acct:{a}:resv") == 0
    assert [m for m in kc.r.zrange("kc:resv:expiry", 0, -1) if m.startswith(f"{rid_b}@")] == [f"{rid_b}@{b}"]
    t.join()
    assert out["r"].status_code == 200


def _events(kc, user: str, since_ms: int) -> list[dict]:
    return [f for _, f in kc.r.xrange("kc:stream:requests", min=f"{since_ms}-0") if f.get("user_id") == user]


def test_keyconnect_refusals_never_cool_down(kc, fake):
    # 3.24 (E110) (a) 404 model_not_available; (b) 503 routing_unavailable is in test_gateway_degraded.py
    ben = kc.user("ben", "platform")
    a = kc.account("A", kc.id("ana"), "platform", models=["other-model"])
    since = int(time.time() * 1000) - 1000
    r = chat(kc.key(ben), kc.model)
    assert r.status_code == 404, r.text
    assert r.json()["error"]["type"].startswith("keyconnect_")
    assert r.headers.get("x-keyconnect-origin") == "gateway"
    assert cooled(kc, a) == []
    assert wait_until(lambda: len(_events(kc, ben, since)) == 1, timeout=10, interval=0.2)
    (ev,) = _events(kc, ben, since)
    assert (ev["origin"], ev["status_class"]) == ("gateway", "gateway_refusal")


def test_litellm_key_limit_is_origin_litellm(kc, fake):
    # 3.24 (E110) (c): LiteLLM's own key rate limit -> origin litellm, 0 cooldowns
    ben = kc.user("ben", "platform")
    a = kc.account("A", kc.id("ana"), "platform")
    r = kc.admin.post("/key/generate", json={"metadata": {"kc_user": ben}, "rpm_limit": 2})
    r.raise_for_status()
    key = r.json()["key"]
    kc._keys.append(key)
    since = int(time.time() * 1000) - 1000
    assert [chat(key, kc.model).status_code for _ in range(2)] == [200, 200]
    limited = chat(key, kc.model)
    assert limited.status_code == 429, limited.text
    assert limited.headers.get("x-keyconnect-origin") != "gateway"
    assert "keyconnect_" not in limited.text
    assert cooled(kc, a) == []
    assert upstream(fake) == [a, a]
    time.sleep(1)
    assert all(ev.get("origin") == "litellm" for ev in _events(kc, ben, since) if ev["status_class"] != "success")


def test_provider_429_sets_exactly_one_cooldown(kc, fake):
    # 3.24 (E110) (d)
    ben, a, b = two_accounts(kc)
    fake.set(a, status=429)
    assert chat(kc.key(ben), kc.model).status_code == 200
    assert cooled(kc, a, b) == [a]


def test_connection_reset_mid_stream_ends_with_an_error_chunk_and_no_retry(kc, fake):
    # 3.83 (X106): the provider drops the connection after 3 Chat Completions chunks -> the client's last chunk is
    # `data: {"error": ...}`; 1 upstream call (no failover after output started: signatures stay valid); failover 0
    ben, a, _ = two_accounts(kc)

    def chunk(text: str) -> dict:
        delta = {"index": 0, "delta": {"content": text}}
        return {"data": {"id": "c1", "object": "chat.completion.chunk", "created": 1, "model": a, "choices": [delta]}}

    fake.set(a, sse=[chunk("a"), chunk("b"), chunk("c"), {"reset": True}])
    since = int(time.time() * 1000) - 1000
    body = {"model": kc.model, "messages": [{"role": "user", "content": "hi"}], "stream": True}
    headers = {"Authorization": f"Bearer {kc.key(ben)}"}
    with httpx.stream("POST", f"{URL}/v1/chat/completions", headers=headers, json=body, timeout=60) as r:
        lines = [x for x in r.iter_lines() if x.startswith("data: ") and x != "data: [DONE]"]
    assert '"error"' in lines[-1], lines
    assert sum('"content"' in x for x in lines[:-1]) == 3, lines
    assert upstream(fake) == [a]
    assert wait_until(lambda: len(_events(kc, ben, since)) == 1, timeout=10, interval=0.2)
    (ev,) = _events(kc, ben, since)
    assert ev.get("failover", "0") == "0", ev
