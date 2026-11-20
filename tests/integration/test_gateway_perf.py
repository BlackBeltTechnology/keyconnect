"""WP-gateway L2 performance: revocation on every LiteLLM replica (P101), one reservation per request id across
replicas (P104), KeyConnect's added latency under load (P110 / P207). Windows follow the test plan; `KC_PERF_SCALE`
(default 1) shrinks counts and `KC_PERF_WINDOW_S` (default 600) the steady-state window for a quick local run."""

import asyncio
import concurrent.futures
import os
import pathlib
import statistics
import subprocess
import tempfile
import threading
import time
import uuid
from collections import Counter

import httpx
import pytest
from kcstack import LITELLM, PROJECT, replica_class, wait_until
from keyconnect_plugin.events import REQUEST_STREAM, RequestEvent

SCALE = float(os.environ.get("KC_PERF_SCALE", "1"))
WINDOW_S = float(os.environ.get("KC_PERF_WINDOW_S", "600"))
CONC = int(os.environ.get("KC_PERF_CONC", "50"))  # max concurrent requests per replica (P110 / P207)
CONFIG = "/app/keyconnect-config.yaml"  # the gateway image's LiteLLM config


def _n(full: int) -> int:
    return max(2, int(full * SCALE))


def test_revocation_within_60s_on_every_replica(kc):
    """P101 (3.72): 2 LiteLLM replicas; 20 keys revoked one after another; each replica sends 1 request/s per key;
    every key answers 401 on both replicas within 60 s of its revoke. A revoke is `/key/block` (what keyconnect-api
    does first; its `/key/delete` follows in the background and can take > 60 s with a large spend table)."""
    me = kc.user("me", "g")
    kc.account("A", me, "g")
    keys_ = [kc.key(me) for _ in range(_n(20))]
    revoked: dict[str, float] = {}
    first_401: dict[tuple[str, str], float] = {}
    stop = threading.Event()

    def poll(key: str, replica: str) -> None:
        with httpx.Client(base_url=LITELLM[replica], headers={"Authorization": f"Bearer {key}"}, timeout=10) as c:
            while not stop.is_set():
                t = time.monotonic()
                if c.get("/v1/models").status_code == 401 and key in revoked:
                    first_401.setdefault((key, replica), t)
                    return
                stop.wait(max(0.0, 1.0 - (time.monotonic() - t)))

    with concurrent.futures.ThreadPoolExecutor(2 * len(keys_)) as pool:
        futs = [pool.submit(poll, k, rep) for k in keys_ for rep in ("a", "b")]
        time.sleep(2)  # every key cached on both replicas
        for k in keys_:
            kc.admin.post("/key/block", json={"key": k}).raise_for_status()
            revoked[k] = time.monotonic()
            time.sleep(1)
        deadline = time.monotonic() + 65
        while len(first_401) < 2 * len(keys_) and time.monotonic() < deadline:
            time.sleep(0.5)
        stop.set()
        for f in futs:
            f.result()
    late = {(k[-6:], rep): round(first_401.get((k, rep), float("inf")) - revoked[k], 1) for k in keys_ for rep in "ab"}
    assert all(v <= 60 for v in late.values()), late


def test_one_reservation_per_request_id_across_replicas(kc, fake):
    """P104 (3.74): 100 request ids, each sent to both replicas at once (200 strategy calls, same
    `x-litellm-call-id`): exactly 100 reservations in redis-kc."""
    me = kc.user("me", "g")
    aid = kc.account("A", me, "g", used_pct=0.0)
    key = kc.key(me)
    fake.set(aid, delay_ms=8000)
    ids = [f"p104-{uuid.uuid4().hex}" for _ in range(_n(100))]

    def send(rid: str, replica: str) -> int:
        return httpx.post(
            f"{LITELLM[replica]}/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "x-litellm-call-id": rid},
            json={"model": kc.model, "messages": [{"role": "user", "content": rid}]},
            timeout=60,
        ).status_code

    with concurrent.futures.ThreadPoolExecutor(2 * len(ids)) as pool:
        futs = [pool.submit(send, rid, rep) for rid in ids for rep in ("a", "b")]
        time.sleep(4)  # every call reserved, none answered yet
        held = kc.r.hkeys(f"kc:acct:{aid}:resv")
        live = [rid for rid in ids if kc.r.exists(f"kc:resv:{rid}")]
        codes = [f.result() for f in futs]
    assert sorted(h for h in held if h.startswith("p104-")) == sorted(ids), (len(held), Counter(codes))
    assert sorted(live) == sorted(ids)


def _plugin_off_replicas(n: int) -> list:
    """`n` clones of the slot's LiteLLM container (conformance `Replica`: same image, env, database, redis) whose
    config has no KeyConnect callback: LiteLLM's own router, no KeyConnect hooks."""
    src = subprocess.run(
        ["docker", "exec", f"{PROJECT}-litellm-1", "cat", CONFIG], capture_output=True, text=True, check=True
    ).stdout
    off = "\n".join(line for line in src.splitlines() if not line.strip().startswith("callbacks:"))
    assert "keyconnect_plugin.hooks" not in off
    path = pathlib.Path(tempfile.mkdtemp()) / "config.yaml"
    path.write_text(off)
    replica = replica_class()
    return [replica(files={str(path): CONFIG}) for _ in range(n)]


def _cpu_ms(containers: list[str]) -> float:
    """CPU time the containers used so far (cgroup v2 `usage_usec`), ms."""
    total = 0
    for name in containers:
        out = subprocess.run(
            ["docker", "exec", name, "cat", "/sys/fs/cgroup/cpu.stat"], capture_output=True, text=True, check=True
        )
        total += int(out.stdout.split()[1])
    return total / 1000


@pytest.mark.skipif(os.environ.get("KC_PERF") != "1", reason="wall-clock budget: KC_PERF=1 on a quiet host")
def test_added_latency_under_load(kc, fake):
    """P110 (3.77) / P207 (7.56), definition agreed with the parent (the spec text says "strategy + reservation time";
    one worker per container, D16, so a closed loop of 50 requests per replica with an instant provider is deep
    saturation, where latency = concurrency x CPU per request and phase noise is +-300 ms). KeyConnect's ADDED
    latency, against 2 plugin-off clones of the LiteLLM container (same image, database, deployments; no KeyConnect
    callback), phases alternated on/off (`KC_PERF_ROUNDS`) to beat host noise:
    - loaded, at equal utilization: each mode's capacity measured (closed loop, 50 per replica, 30 s), then an open
      loop at 70% of that mode's own capacity (an operator sizes replicas for the gateway they run), at most 50 in
      flight per replica, 10 min per mode in total (`KC_PERF_WINDOW_S`): p95(on) - p95(off) <= 10 ms,
      p99(on) - p99(off) <= 25 ms, and the plugin's CPU cost (cgroup CPU per request, on - off) <= 3 ms; the
      plugin's capacity cost (1 - capacity on / off) is reported;
    - concurrency 1 per replica (closed loop): p95 added <= 10 ms, p99 added <= 25 ms.
    The plugin's own strategy + reservation time (`RequestEvent.route_ms`) is reported."""
    me = kc.user("me", "g")
    for i in range(4):  # the caller's own accounts: no limit, no gift maths in the way of the measurement
        kc.account(f"A{i}", me, "g", used_pct=0.0)
    keys_ = [kc.key(me) for _ in range(25)]
    rounds = int(os.environ.get("KC_PERF_ROUNDS", "4"))

    async def send(c: httpx.AsyncClient, n: int, lat: list[float] | None, codes: Counter) -> None:
        t = time.perf_counter()
        try:
            r = await c.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {keys_[n % 25]}"},
                json={"model": kc.model, "messages": [{"role": "user", "content": f"{n} {uuid.uuid4().hex}"}]},
            )
            code: int | str = r.status_code
        except httpx.TransportError as e:
            code = type(e).__name__
        if lat is not None:
            lat.append((time.perf_counter() - t) * 1000)
            codes[code] += 1

    async def closed(clients, conc: int, seconds: float, lat, codes) -> None:
        async def loop(c, n):
            while time.monotonic() < stop:
                await send(c, n, lat, codes)

        stop = time.monotonic() + seconds
        await asyncio.gather(*(loop(c, n) for c in clients for n in range(conc)))

    async def opened(clients, rps: float, seconds: float, lat, codes) -> None:
        """`rps` per replica, at most CONC in flight per replica (a tick finding CONC in flight counts `busy`)."""

        async def ticker(c):
            sem, tasks, n, start = asyncio.Semaphore(CONC), set(), 0, time.monotonic()
            while (now := time.monotonic()) < start + seconds:
                if sem.locked():
                    codes["busy"] += 1
                else:
                    await sem.acquire()
                    task = asyncio.create_task(send(c, n, lat, codes))
                    task.add_done_callback(lambda _t: sem.release())
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                n += 1
                await asyncio.sleep(max(0.0, start + n / rps - now))
            await asyncio.gather(*tasks)

        await asyncio.gather(*(ticker(c) for c in clients))

    def unblock() -> None:  # WP-sync's reconcile blocks KcWorld keys every 5 minutes
        for k in keys_:
            kc.admin.post("/key/unblock", json={"key": k})

    async def run(urls: list[str], containers: list[str], kind: str, arg: float, seconds: float, out: dict) -> None:
        limits = httpx.Limits(max_connections=CONC + 10)
        clients = [httpx.AsyncClient(base_url=u, timeout=60, limits=limits) for u in urls]
        try:
            await closed(clients, 1 if kind == "c1" else CONC, 10, None, Counter())  # warm caches, connections
            unblock()
            lat: list[float] = []
            cpu = _cpu_ms(containers)
            if kind == "open":
                await opened(clients, arg, seconds, lat, out["codes"])
            else:
                await closed(clients, int(arg), seconds, lat, out["codes"])
            out["cpu"].append((_cpu_ms(containers) - cpu) / max(1, len(lat)))
            out["lat"] += lat
        finally:
            for c in clients:
                await c.aclose()

    def mode() -> dict:
        return {"lat": [], "cpu": [], "codes": Counter()}

    on_urls, on_names = [LITELLM["a"], LITELLM["b"]], [f"{PROJECT}-litellm-1", f"{PROJECT}-litellm-b-1"]
    sec, usec = kc.r.time()  # stream ids are redis-kc's clock: read events after this one
    replicas = _plugin_off_replicas(2)
    try:
        for rep in replicas:
            assert wait_until(rep.ready, timeout=400, interval=3), "plugin-off replica did not start"
        off_urls, off_names = [rep.url for rep in replicas], [rep.name for rep in replicas]
        phases = (("on", on_urls, on_names), ("off", off_urls, off_names))
        cap: dict[str, float] = {}
        for name, urls, names in phases:  # capacity: closed loop, CONC per replica, 30 s
            sat = mode()
            asyncio.run(run(urls, names, "closed", CONC, 30, sat))
            cap[name] = len(sat["lat"]) / 30 / len(urls)  # per replica
        c1 = {"on": mode(), "off": mode()}
        loaded = {"on": mode(), "off": mode()}
        for _ in range(rounds):
            for name, urls, names in phases:
                asyncio.run(run(urls, names, "c1", 1, max(10.0, WINDOW_S / rounds / 4), c1[name]))
                asyncio.run(run(urls, names, "open", 0.7 * cap[name], WINDOW_S / rounds, loaded[name]))
    finally:
        for rep in replicas:
            rep.stop()
    time.sleep(3)  # last events written
    evs = [RequestEvent.from_fields(f) for _, f in kc.r.xrange(REQUEST_STREAM, min=f"{sec * 1000 + usec // 1000}-0")]
    route = [e.route_ms for e in evs if e.user_id == me and e.route_ms is not None]

    def q(xs: list[float]) -> list[float]:
        return statistics.quantiles(xs, n=100)

    def added(m: dict) -> tuple[float, float]:
        on, off = q(m["on"]["lat"]), q(m["off"]["lat"])
        return on[94] - off[94], on[98] - off[98]

    def line(m: dict) -> str:
        return " ".join(
            f"{k} {len(v['lat'])} {dict(v['codes'])} p50 {q(v['lat'])[49]:.1f} p95 {q(v['lat'])[94]:.1f} "
            f"p99 {q(v['lat'])[98]:.1f} cpu {statistics.mean(v['cpu']):.2f} ms;"
            for k, v in m.items()
        )

    a_load, a_c1 = added(loaded), added(c1)
    cpu_cost = statistics.mean(loaded["on"]["cpu"]) - statistics.mean(loaded["off"]["cpu"])
    qr = q(route)
    cost_pct = 100 * (1 - cap["on"] / cap["off"])
    print(
        f"P110/P207 capacity on {cap['on']:.1f} off {cap['off']:.1f} rps/replica (plugin capacity cost "
        f"{cost_pct:.1f}%), open loop at 70% of each, {rounds} rounds"
    )
    print(f"  loaded: {line(loaded)} added p95 {a_load[0]:.1f} p99 {a_load[1]:.1f} ms, CPU cost {cpu_cost:.2f} ms")
    print(f"  conc 1: {line(c1)} added p95 {a_c1[0]:.1f} p99 {a_c1[1]:.1f} ms")
    print(f"  route_ms {len(route)} p50 {qr[49]:.2f} p95 {qr[94]:.2f} p99 {qr[98]:.2f} ms")
    for m in (*loaded.values(), *c1.values()):
        assert len(m["lat"]) >= 200 and m["codes"][200] >= 0.99 * len(m["lat"]), m["codes"]
    assert a_load[0] <= 10 and a_load[1] <= 25 and cpu_cost <= 3, (a_load, cpu_cost)
    assert a_c1[0] <= 10 and a_c1[1] <= 25, a_c1
