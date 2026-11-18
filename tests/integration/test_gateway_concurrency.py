"""L2: concurrency plans and the shared active set (quota "Rate-limited and unlimited plans share by concurrency",
"Gate decisions use the shared ledger"). Accounts on `rate_limited` plans split their parallel slots per person
active in the last 15 minutes (`kc:active:{account}`), one slot held for the owner."""

import threading
import time

import httpx
from kcstack import LITELLM, wait_until


def chat(base: str, key: str, model: str, text: str = "hi") -> httpx.Response:
    return httpx.post(
        f"{base}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": text}]},
        timeout=60,
    )


def parallel(base: str, keys: list[str], model: str) -> list[httpx.Response]:
    """Overlapping requests, each its own conversation (no pin), started 300 ms apart (a decision and its
    reservation are two steps, so simultaneous decisions could all see the same in-flight count)."""
    out: list = [None] * len(keys)

    def run(i: int) -> None:
        out[i] = chat(base, keys[i], model, f"conversation {i}")

    ts = [threading.Thread(target=run, args=(i,)) for i in range(len(keys))]
    for t in ts:
        t.start()
        time.sleep(0.3)
    for t in ts:
        t.join()
    return out


def upstream(fake) -> list[str]:
    return [r["body"]["model"] for r in fake.requests()]


def rate_limited(kc, name: str, owner: str, slots: int) -> str:
    return kc.account(name, owner, "platform", plan="rate_limited", parallel_limit=slots, used_pct=0.0)


def test_split_is_per_person_not_per_key(kc, fake):
    # 7.12 (E201): 7 slots, 2 others active + Priya = 3 people -> (7 - 1) // 3 = 2 slots for Priya even with
    # 2 keys x 2 parallel; her other 2 requests go to her next source
    priya = kc.user("priya", "platform")
    x = rate_limited(kc, "X", kc.id("ana"), 7)
    y = rate_limited(kc, "Y", kc.id("kenji"), 5)  # ranks after X while X has more free slots
    now = kc.now_ms()
    kc.r.zadd(f"kc:active:{x}", {kc.id("u1"): now, kc.id("u2"): now})
    fake.set(x, delay_ms=3000)
    fake.set(y, delay_ms=3000)
    k1, k2 = kc.key(priya), kc.key(priya)
    rs = parallel(LITELLM["a"], [k1, k1, k2, k2], kc.model)
    assert [r.status_code for r in rs] == [200] * 4, [r.text for r in rs]
    calls = upstream(fake)
    assert sorted(calls) == sorted([x, x, y, y])


def test_second_replica_sees_the_first_replicas_active_set(kc, fake, litellm_admin):
    # 7.41 (E219): Priya served on replica A puts her in X's active set; Kenji's 2 parallel requests on replica B
    # split X's 2 free slots by 2 people -> 1 on X, 1 on the next source
    priya, kenji = kc.user("priya", "platform"), kc.user("kenji", "platform")
    x = rate_limited(kc, "X", kc.id("ana"), 3)
    y = rate_limited(kc, "Y", kc.id("omar"), 2)
    assert wait_until(
        lambda: litellm_admin["b"].get("/v1/model/info").json()["data"].__str__().count(f"dep-{x}") > 0,
        timeout=60,
        interval=1,
    )
    kc.r.zadd(f"kc:active:{x}", {kenji: kc.now_ms()})
    assert chat(LITELLM["a"], kc.key(priya), kc.model).status_code == 200
    assert upstream(fake) == [x]
    assert kc.r.zscore(f"kc:active:{x}", priya) is not None
    fake.reset()
    fake.set(x, delay_ms=3000)
    fake.set(y, delay_ms=3000)
    key = kc.key(kenji)
    rs = parallel(LITELLM["b"], [key, key], kc.model)
    assert [r.status_code for r in rs] == [200, 200], [r.text for r in rs]
    assert sorted(upstream(fake)) == sorted([x, y])
