"""L2: conversation pins (gateway-runtime "Pins are scoped and re-validated", "Failover keeps signatures valid").
Turns of one conversation share a `session-id` header; the pin lives in `kc:pin:{key_hash}:{conv_hash}`."""

import httpx
from kcstack import LITELLM

URL = LITELLM["a"]


def turn(key: str, model: str, session: str) -> httpx.Response:
    return httpx.post(
        f"{URL}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", "session-id": session},
        json={"model": model, "messages": [{"role": "user", "content": "hi"}]},
        timeout=60,
    )


def upstream(fake) -> list[str]:
    return [r["body"]["model"] for r in fake.requests()]


def pinned_to(kc, account: str) -> int:
    return kc.r.zcard(f"kc:acct:{account}:pins")


def test_pin_dropped_when_the_caller_changes_group(kc, fake):
    # 3.20 (E119): Ben pinned to platform account A, moved to research -> A gets 0 calls, the pin is removed
    ben = kc.user("ben", "platform")
    a = kc.account("A", kc.id("ana"), "platform")
    r_acct = kc.account("R", kc.id("cara"), "research")
    key = kc.key(ben)
    assert turn(key, kc.model, "conv-1").status_code == 200
    assert upstream(fake) == [a]
    assert pinned_to(kc, a) == 1
    kc._hset(f"kc:user:{ben}", {"group_id": kc.id("research")})
    kc.r.srem(f"kc:group:{kc.id('platform')}:members", ben)
    kc._sadd(f"kc:group:{kc.id('research')}:members", ben)
    assert turn(key, kc.model, "conv-1").status_code == 200
    assert upstream(fake) == [a, r_acct]
    assert pinned_to(kc, a) == 0
    pins = [k for k in kc.r.scan_iter(match="kc:pin:*") if kc.r.hget(k, "account_id") == a]
    assert pins == []


def test_pinned_family_closed_is_no_room_not_another_family(kc, fake):
    # 3.70 (E139): both own Claude accounts cool down (900 s, 1500 s); a Copilot account with room serves the
    # model -> 429 no_room with Retry-After 900, 0 calls to Copilot (a signature would not survive the switch)
    ben = kc.user("ben", "platform")
    c1 = kc.account("C1", ben, "platform", used_pct=1.0, family="anthropic", provider="anthropic")
    c2 = kc.account("C2", ben, "platform", used_pct=2.0, family="anthropic", provider="anthropic")
    cop = kc.account("K", kc.id("ana"), "platform", used_pct=0.0, family="copilot", provider="github_copilot")
    key = kc.key(ben)
    assert turn(key, kc.model, "conv-2").status_code == 200
    assert upstream(fake) == [c1]
    kc.cool(c1, 900)
    kc.cool(c2, 1500)
    r = turn(key, kc.model, "conv-2")
    assert r.status_code == 429, r.text
    assert r.json()["error"]["type"] == "keyconnect_no_room"
    assert r.headers.get("x-keyconnect-origin") == "gateway"
    assert 898 <= int(r.headers["retry-after"]) <= 900
    assert cop not in upstream(fake)
