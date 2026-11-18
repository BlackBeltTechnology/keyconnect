"""L2: the KeyConnect strategy and hooks inside the real LiteLLM (core path).

Group isolation, reservations while a request is open, provider 429 -> ledger cooldown + one gateway retry on
another account, empty output -> 502, one request event per request.
"""

import threading
import time

import httpx
from kcstack import LITELLM, wait_until

URL = LITELLM["a"]


def chat(key: str, model: str, **kw) -> httpx.Response:
    return httpx.post(
        f"{URL}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": "hi"}], **kw},
        timeout=60,
    )


def upstream_models(fake) -> list[str]:
    return [r["body"]["model"] for r in fake.requests()]


def test_key_routes_only_to_its_group(kc, fake):
    # gateway-runtime "Group isolation in the strategy" / "One routing locus"
    ben = kc.user("ben", "platform")
    kc.user("cara", "research")
    p = kc.account("P", kc.id("ana"), "platform")
    kc.account("R", kc.id("cara"), "research", used_pct=0.0)
    key = kc.key(ben)
    for _ in range(5):
        r = chat(key, kc.model)
        assert r.status_code == 200, r.text
    assert set(upstream_models(fake)) == {p}


def test_model_served_only_in_another_group_is_404(kc, fake):
    # 3.12 (E106) shape: Cara's research account gets 0 calls; KeyConnect 404 with the gateway origin header
    ben = kc.user("ben", "platform")
    kc.account("P", kc.id("ana"), "platform", models=["something-else"])
    kc.account("R", kc.id("cara"), "research")
    r = chat(kc.key(ben), kc.model)
    assert r.status_code == 404, r.text
    assert r.headers.get("x-keyconnect-origin") == "gateway"
    assert "keyconnect_model_not_available" in r.text
    assert upstream_models(fake) == []


def test_reservation_held_while_open_and_settled_after(kc, fake):
    # gateway-runtime "Reservation lifecycle", quota "Default reservation"
    ben = kc.user("ben", "platform")
    p = kc.account("P", kc.id("ana"), "platform")
    key = kc.key(ben)
    fake.set(p, delay_ms=2000)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", chat(key, kc.model)))
    t.start()
    assert wait_until(lambda: kc.r.hlen(f"kc:acct:{p}:resv") == 1, timeout=10, interval=0.1)
    (entry,) = kc.r.hvals(f"kc:acct:{p}:resv")
    assert entry.startswith(f"{ben}|spare|0.5|")
    t.join()
    assert out["r"].status_code == 200
    assert wait_until(lambda: kc.r.hlen(f"kc:acct:{p}:resv") == 0, timeout=10, interval=0.1)
    assert wait_until(lambda: kc.r.zcard(f"kc:spend:{p}") == 1, timeout=10, interval=0.1)


def test_provider_429_cools_down_and_retries_elsewhere(kc, fake):
    # gateway-runtime "Retry enabled" + "Provider 429 cools down only in the ledger"
    ben = kc.user("ben", "platform")
    p = kc.account("P", kc.id("ana"), "platform", used_pct=5.0)
    q = kc.account("Q", kc.id("kenji"), "platform", used_pct=20.0)
    key = kc.key(ben)
    fake.set(p, status=429)
    r = chat(key, kc.model)
    assert r.status_code == 200, r.text
    assert upstream_models(fake) == [p, q]
    until = int(kc.r.hget(f"kc:cool:{p}", "until_ms") or 0)
    assert until > kc.now_ms() + 50_000
    assert chat(key, kc.model).status_code == 200
    assert upstream_models(fake) == [p, q, q]


def test_empty_output_is_502(kc, fake):
    # spike 2.14 / gateway output guard
    ben = kc.user("ben", "platform")
    p = kc.account("P", kc.id("ana"), "platform")
    fake.set(
        p,
        body={
            "id": "x",
            "object": "chat.completion",
            "created": 1,
            "model": p,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": None}, "finish_reason": "stop"}],
        },
    )
    r = chat(kc.key(ben), kc.model)
    assert r.status_code == 502, r.text
    assert "keyconnect_empty_output" in r.text
    assert r.headers.get("x-keyconnect-origin") == "gateway"


def test_one_request_event_per_request(kc, fake):
    ben = kc.user("ben", "platform")
    p = kc.account("P", kc.id("ana"), "platform")
    start = f"{int(time.time() * 1000) - 1000}-0"
    assert chat(kc.key(ben), kc.model).status_code == 200

    def mine():
        return [f for _, f in kc.r.xrange("kc:stream:requests", min=start) if f.get("user_id") == ben]

    assert wait_until(lambda: len(mine()) == 1, timeout=10, interval=0.2)
    time.sleep(1)
    (ev,) = mine()
    assert (ev["account_id"], ev["status_class"], ev["group_id"]) == (p, "success", kc.id("platform"))
