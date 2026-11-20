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
    """Overlapping requests, each its own conversation (no pin), started 1 s apart (a decision and its
    reservation are two steps, so simultaneous decisions could all see the same in-flight count)."""
    out: list = [None] * len(keys)

    def run(i: int) -> None:
        out[i] = chat(base, keys[i], model, f"conversation {i}")

    ts = [threading.Thread(target=run, args=(i,)) for i in range(len(keys))]
    for t in ts:
        t.start()
        time.sleep(1.0)
    for t in ts:
        t.join()
    return out


def upstream(fake) -> list[str]:
    return [r["body"]["model"] for r in fake.requests() if r.get("body")]  # chat posts; not bodiless GETs (model list)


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
    fake.set(x, delay_ms=6000)
    fake.set(y, delay_ms=6000)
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
    fake.set(x, delay_ms=6000)
    fake.set(y, delay_ms=6000)
    key = kc.key(kenji)
    rs = parallel(LITELLM["b"], [key, key], kc.model)
    assert [r.status_code for r in rs] == [200, 200], [r.text for r in rs]
    assert sorted(upstream(fake)) == sorted([x, y])


def burst(jobs: list[tuple[str, str]], model: str, tag: str) -> list[httpx.Response]:
    """All requests at once, each a new conversation (`tag` keeps them new across runs), `jobs` = (base, key)."""
    out: list = [None] * len(jobs)
    go = threading.Barrier(len(jobs))

    def run(i: int) -> None:
        go.wait()
        out[i] = chat(jobs[i][0], jobs[i][1], model, f"burst {tag} conversation {i}")

    ts = [threading.Thread(target=run, args=(i,)) for i in range(len(jobs))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return out


def test_parallel_reservations_never_exceed_the_limit(kc, fake, litellm_admin):
    # 7.52 (P201): 2 replicas; limit 60%, at 50%, leftovers off; 8 non-owner people start 200 parallel new
    # conversations with 0.5% reservations, 20 runs; final usage - 60% <= 2.0 pp in every run. Each served
    # request costs its 0.5% reservation (no observed rate), so final usage = 50% + 0.5% x served. The fake
    # provider does not move the window, so every served request must still be in flight when the last one is
    # decided: answers take 20 s and the burst must reach the provider within that.
    x = kc.account("X", kc.id("ben"), "platform", used_pct=50.0)
    people = [kc.user(f"p{i}", "platform") for i in range(8)]
    keys = [kc.key(p) for p in people]
    assert wait_until(
        lambda: f"dep-{x}" in str(litellm_admin["b"].get("/v1/model/info").json()["data"]), timeout=60, interval=1
    )
    jobs = [(LITELLM["ab"[i % 2]], keys[i % 8]) for i in range(200)]
    for run in range(20):
        for k in keys:  # WP-sync's reconcile blocks KcWorld keys (users not in Postgres) every 5 minutes
            kc.admin.post("/key/unblock", json={"key": k})
        fake.reset()
        fake.set(x, delay_ms=20000)
        t0 = time.time()
        rs = burst(jobs, kc.model, f"run {run}")
        arrived = [r["at"] for r in fake.requests()]
        assert arrived and max(arrived) - t0 < 20, "burst slower than one answer: usage model invalid"
        odd = [r.text for r in rs if r.status_code not in (200, 429) and "Key is blocked" not in r.text]
        assert not odd, odd[:3]
        served = upstream(fake).count(x)
        assert served >= 1
        assert 50.0 + 0.5 * served - 60.0 <= 2.0, (run, served)
        assert wait_until(lambda: kc.r.hlen(f"kc:acct:{x}:resv") == 0, timeout=30, interval=0.5)
