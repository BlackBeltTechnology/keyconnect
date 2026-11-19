"""WP-gateway L2 long performance runs (test plan P103, P202, P206). Each runs for 30-70 minutes at full scale, so
they only run with `KC_PERF_LONG=1`, each on a freshly recreated slot (`ops/test-stack.sh N down -v`; the runs leave
many LiteLLM spend rows). `KC_PERF_SCALE` (default 1) shrinks the windows and counts for a quick local check.
Traffic goes through Caddy (`PROXY`), which spreads it over both LiteLLM replicas (and fails over on a kill)."""

import asyncio
import os
import subprocess
import threading
import time
import uuid
from collections import Counter

import httpx
import pytest
from kcstack import PROJECT, PROXY

SCALE = float(os.environ.get("KC_PERF_SCALE", "1"))
pytestmark = pytest.mark.skipif(os.environ.get("KC_PERF_LONG") != "1", reason="long perf run: KC_PERF_LONG=1")


def _chunk(model: str, delta: dict, finish: str | None = None) -> dict:
    return {
        "id": "chatcmpl-perf",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


def slow_stream(model: str, pause_ms: int) -> list[dict]:
    """A streamed answer: first token at once, the rest after `pause_ms`."""
    return [
        {"data": _chunk(model, {"role": "assistant", "content": "first"})},
        {"sleep_ms": pause_ms},
        {"data": _chunk(model, {"content": " last"}, "stop")},
        {"data": "[DONE]"},
    ]


def reservations(r, now_ms: int) -> dict[str, int]:
    """Live reservations in redis-kc: `kc:resv:*` records and unexpired `kc:acct:*:resv` entries."""
    records = sum(1 for k in r.scan_iter("kc:resv:*", count=1000) if k != "kc:resv:expiry")  # not the index
    entries = 0
    for k in r.scan_iter("kc:acct:*:resv", count=1000):
        entries += sum(1 for v in r.hvals(k) if int(float(v.rsplit("|", 1)[1])) > now_ms)
    return {"records": records, "entries": entries}


class Load:
    """Open-loop streamed chat load through Caddy: `rps` for `seconds`; every `abort_every`-th request is dropped by
    the client `abort_s` after it started reading. Tracks in-flight requests (client view) and status codes."""

    def __init__(self, keys: list[str], model: str):
        self.keys, self.model = keys, model
        self.inflight = self.peak_inflight = 0
        self.codes: Counter = Counter()

    async def one(self, c: httpx.AsyncClient, n: int, abort_s: float | None, hold_s: float = 0.0) -> None:
        """`hold_s`: a dropped request still counts as in flight until then (from its start): the gateway notices
        the gone client only at its next write, when the provider sends the next chunk."""
        started = time.monotonic()
        code: int | str = "error"
        self.inflight += 1
        self.peak_inflight = max(self.peak_inflight, self.inflight)
        body = {"model": self.model, "stream": True, "messages": [{"role": "user", "content": f"{n} {uuid.uuid4()}"}]}
        try:
            async with c.stream(
                "POST",
                "/v1/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {self.keys[n % len(self.keys)]}"},
            ) as r:
                if abort_s is None:
                    async for _ in r.aiter_bytes():
                        pass
                    code = r.status_code
                else:
                    try:
                        async with asyncio.timeout(abort_s):
                            async for _ in r.aiter_bytes():
                                pass
                        code = r.status_code
                    except TimeoutError:
                        code = "aborted"
        except httpx.HTTPError as e:
            code = type(e).__name__
        finally:
            if code == "aborted":
                await asyncio.sleep(max(0.0, started + hold_s - time.monotonic()))
            self.inflight -= 1
        self.codes[code] += 1

    async def run(self, rps: float, seconds: float, abort_every: int, abort_s: float, hold_s: float = 0.0) -> None:
        limits = httpx.Limits(max_connections=1000, max_keepalive_connections=200)
        async with httpx.AsyncClient(base_url=PROXY, timeout=120, limits=limits) as c:
            tasks: set[asyncio.Task] = set()
            start, n = time.monotonic(), 0
            while (now := time.monotonic()) < start + seconds:
                t = asyncio.create_task(self.one(c, n, abort_s if n % abort_every == 0 else None, hold_s))
                tasks.add(t)
                t.add_done_callback(tasks.discard)
                n += 1
                await asyncio.sleep(max(0.0, start + n / rps - now))
            await asyncio.gather(*tasks)


def _sampler(kc, stop: threading.Event, out: dict, every_s: float = 0.5) -> threading.Thread:
    def run() -> None:
        while not stop.is_set():
            out["peak_records"] = max(out.get("peak_records", 0), reservations(kc.r, kc.now_ms())["records"])
            stop.wait(every_s)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def _keep_keys_unblocked(kc, keys: list[str], stop: threading.Event) -> threading.Thread:
    """WP-sync's reconcile blocks keys it does not know (KcWorld keys) every 5 minutes."""

    def run() -> None:
        while not stop.wait(60):
            for k in keys:
                try:
                    kc.admin.post("/key/unblock", json={"key": k})
                except httpx.HTTPError:  # replica a restarting (P202 kills it)
                    pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def _wait_zero(kc, seconds: float) -> tuple[float | None, dict]:
    """Seconds until no live reservation is left (None: still some after `seconds`), and the last count."""
    start = time.monotonic()
    while True:
        left = reservations(kc.r, kc.now_ms())
        if left == {"records": 0, "entries": 0}:
            return time.monotonic() - start, left
        if time.monotonic() - start > seconds:
            return None, left
        time.sleep(5)


def test_p103_reservations_released_after_disconnects_and_errors(kc, fake):
    """P103 (3.73): 2,000 streamed requests over 30 min on 2 replicas, 20% dropped by the client at 5 s, 5% answered
    500 by the provider: no `kc:` reservation left within 10 min after the load; peak reservations <= peak in-flight
    requests."""
    me = kc.user("me", "g")
    accounts = [kc.account(n, me, "g", used_pct=0.0) for n in ("A", "B")]
    for aid in accounts:
        fake.set(aid, sse=slow_stream(aid, 6000), fail_every=20)
    keys = [kc.key(me) for _ in range(4)]
    load, stop, peaks = Load(keys, kc.model), threading.Event(), {}
    threads = [_sampler(kc, stop, peaks), _keep_keys_unblocked(kc, keys, stop)]
    n, seconds = int(2000 * SCALE), 1800 * SCALE
    try:
        asyncio.run(load.run(n / seconds, seconds, abort_every=5, abort_s=5.0, hold_s=7.0))
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=70)
    took, left = _wait_zero(kc, 600)
    print(
        f"P103 codes {dict(load.codes)} peak reservations {peaks} peak in flight {load.peak_inflight} zero after {took}"
    )
    assert took is not None, left
    assert peaks.get("peak_records", 0) <= load.peak_inflight, (peaks, load.peak_inflight)
    assert load.codes["aborted"] >= 0.9 * n / 5  # the disconnects really happened (minus those answered 500)


def test_p202_reservations_expire_with_replicas_killed(kc, fake):
    """P202 (7.53): 50 streamed requests/s for 60 min, 20% aborted by the client, one LiteLLM replica SIGKILLed every
    10 min (a, b alternately; started again 5 s later): no live reservation 10 min after the load stops."""
    me = kc.user("me", "g")
    accounts = [kc.account(f"A{i}", me, "g", used_pct=0.0) for i in range(4)]

    def rules() -> None:
        for aid in accounts:
            fake.set(aid, sse=slow_stream(aid, 2000))

    rules()
    keys = [kc.key(me) for _ in range(25)]
    load, stop = Load(keys, kc.model), threading.Event()
    seconds = 3600 * SCALE
    kills: list[str] = []

    def killer() -> None:
        replicas = [f"{PROJECT}-litellm-1", f"{PROJECT}-litellm-b-1"]
        while not stop.wait(600 * SCALE):
            if len(kills) >= 5:  # 10, 20, 30, 40, 50 min: none at the very end of the load
                return
            name = replicas[len(kills) % 2]
            subprocess.run(["docker", "kill", "--signal", "KILL", name], check=True, capture_output=True)
            kills.append(name)
            # `docker kill` counts as a manual stop (no restart policy): the orchestrator's restart, 5 s later
            time.sleep(5)
            subprocess.run(["docker", "start", name], check=True, capture_output=True)

    def trim_fake_log() -> None:  # the fake provider keeps every request: reset it (and its rules) every 5 min
        while not stop.wait(300):
            fake.reset()
            rules()

    threads = [
        _keep_keys_unblocked(kc, keys, stop),
        threading.Thread(target=killer, daemon=True),
        threading.Thread(target=trim_fake_log, daemon=True),
    ]
    for t in threads[1:]:
        t.start()
    try:
        asyncio.run(load.run(50, seconds, abort_every=5, abort_s=1.0))
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=70)
    time.sleep(600 * SCALE)  # the metric is taken 10 min after the load stops
    left = reservations(kc.r, kc.now_ms())
    print(f"P202 codes {dict(load.codes)} kills {kills} left after 10 min {left}")
    assert len(kills) == min(5, int(seconds // (600 * SCALE)))
    assert left == {"records": 0, "entries": 0}, left


def test_p206_rate_limited_owner_always_served_others_split(kc, fake):
    """P206 (7.55): Ana's 7-slot `rate_limited` account X; 3 others keep 3 requests each open (more than their
    share; the rest goes to an unlimited account Y or waits); Ana sends 1 request every 30 s for 30 min: 100% of
    hers are served by X without waiting, and no other person ever holds more than 2 of X's slots."""
    ana = kc.user("ana", "platform")
    others = [kc.user(f"u{i}", "platform") for i in range(3)]
    x = kc.account("X", ana, "platform", plan="rate_limited", parallel_limit=7, used_pct=0.0)
    # Y ranks after X while X has more free slots (7 > 4); each other person gets 1 of Y's 4
    y = kc.account("Y", kc.id("omar"), "platform", plan="unlimited", parallel_limit=4, used_pct=0.0)
    delay_ms = 5000
    fake.set(x, delay_ms=delay_ms)
    fake.set(y, delay_ms=delay_ms)
    ana_key, other_keys = kc.key(ana), {u: kc.key(u) for u in others}
    now = kc.now_ms()  # all three active from the start (the split counts people active in the last 15 min)
    kc.r.zadd(f"kc:active:{x}", dict.fromkeys(others, now))
    seconds, stop = 1800 * SCALE, threading.Event()
    per_person: Counter = Counter()  # max slots of X held by each person at any sample

    measuring = threading.Event()  # after the warm-up: every other person active, shares settled

    def sample() -> None:
        while not stop.is_set():
            if not measuring.is_set():
                stop.wait(0.2)
                continue
            now = Counter(v.split("|", 1)[0] for v in kc.r.hvals(f"kc:acct:{x}:resv"))
            for u, held in now.items():
                per_person[u] = max(per_person[u], held)
            stop.wait(0.2)

    def other(u: str) -> None:
        with httpx.Client(base_url=PROXY, timeout=60) as c:
            n = 0
            while not stop.is_set():
                n += 1
                r = c.post(
                    "/v1/chat/completions",
                    headers={"Authorization": f"Bearer {other_keys[u]}"},
                    json={"model": kc.model, "messages": [{"role": "user", "content": f"{u} {n} {uuid.uuid4()}"}]},
                )
                if r.status_code != 200:  # no room anywhere: try again shortly
                    stop.wait(0.5)

    threads = [
        threading.Thread(target=sample, daemon=True),
        _keep_keys_unblocked(kc, [ana_key, *other_keys.values()], stop),
    ]
    threads += [threading.Thread(target=other, args=(u,), daemon=True) for u in others for _ in range(3)]
    for t in threads:
        if not t.is_alive():
            t.start()
    ana_results: list[tuple[int, float, str]] = []
    try:
        time.sleep(15)  # the others are active and saturating
        measuring.set()
        start = time.monotonic()
        i = 0
        while time.monotonic() < start + seconds:
            tag = f"ana-{i}-{uuid.uuid4().hex[:8]}"
            t0 = time.monotonic()
            r = httpx.post(
                f"{PROXY}/v1/chat/completions",
                headers={"Authorization": f"Bearer {ana_key}"},
                json={"model": kc.model, "messages": [{"role": "user", "content": tag}]},
                timeout=60,
            )
            ana_results.append((r.status_code, time.monotonic() - t0, tag))
            served_by = [q["body"]["model"] for q in fake.requests() if tag in str(q["body"].get("messages"))]
            ana_results[-1] = (r.status_code, ana_results[-1][1], served_by[0] if served_by else "none")
            i += 1
            time.sleep(max(0.0, start + i * 30 - time.monotonic()))
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=70)
    print(f"P206 ana {len(ana_results)} requests, slots held per person {dict(per_person)}")
    bad = [(code, round(s, 1), on) for code, s, on in ana_results if code != 200 or on != x or s > delay_ms / 1000 + 3]
    assert ana_results and not bad, bad  # served by X, no queueing (answer within the provider's own time + 3 s)
    assert all(per_person[u] <= 2 for u in others), dict(per_person)
    assert y in {q["body"]["model"] for q in fake.requests()}  # the others' excess went elsewhere
