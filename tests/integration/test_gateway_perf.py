"""WP-gateway L2 performance: revocation on every LiteLLM replica (P101), one reservation per request id across
replicas (P104), KeyConnect's added latency under load (P110 / P207). Windows follow the test plan; `KC_PERF_SCALE`
(default 1) shrinks counts and `KC_PERF_WINDOW_S` (default 600) the steady-state window for a quick local run."""

import asyncio
import concurrent.futures
import importlib.util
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
from kcstack import LITELLM, ROOT, wait_until
from keyconnect_plugin.events import REQUEST_STREAM, RequestEvent

SCALE = float(os.environ.get("KC_PERF_SCALE", "1"))
WINDOW_S = float(os.environ.get("KC_PERF_WINDOW_S", "600"))
CONC = int(os.environ.get("KC_PERF_CONC", "50"))  # concurrent requests per replica (P110 / P207)
CONFIG = "/app/keyconnect-config.yaml"  # the gateway image's LiteLLM config


def _n(full: int) -> int:
    return max(2, int(full * SCALE))


def test_revocation_within_60s_on_every_replica(kc):
    """P101 (3.72): 2 LiteLLM replicas; 20 keys revoked one after another; each replica sends 1 request/s per key;
    every key answers 401 on both replicas within 60 s of its revoke."""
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
            kc.admin.post("/key/delete", json={"keys": [k]}).raise_for_status()
            revoked[k] = time.monotonic()
            time.sleep(1)
        deadline = time.monotonic() + 65
        while len(first_401) < 2 * len(keys_) and time.monotonic() < deadline:
            time.sleep(0.5)
        stop.set()
        for f in futs:
            f.result()
    kc._keys.clear()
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
    spec = importlib.util.spec_from_file_location("kc_replica", ROOT / "tests/conformance/replica.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    src = subprocess.run(
        ["docker", "exec", mod.SOURCE, "cat", CONFIG], capture_output=True, text=True, check=True
    ).stdout
    off = "\n".join(line for line in src.splitlines() if not line.strip().startswith("callbacks:"))
    assert "keyconnect_plugin.hooks" not in off
    path = pathlib.Path(tempfile.mkdtemp()) / "config.yaml"
    path.write_text(off)
    return [mod.Replica(files={str(path): CONFIG}) for _ in range(n)]


def _cpu_ms(containers: list[str]) -> float:
    """CPU time the containers used so far (cgroup v2 `usage_usec`), ms."""
    total = 0
    for name in containers:
        out = subprocess.run(
            ["docker", "exec", name, "cat", "/sys/fs/cgroup/cpu.stat"], capture_output=True, text=True, check=True
        )
        total += int(out.stdout.split()[1])
    return total / 1000


def test_added_latency_under_load(kc, fake):
    """P110 (3.77) / P207 (7.56): 50 concurrent requests per replica, 2 replicas, the fake provider answering at
    once, 10 min steady state per phase. The budget is KeyConnect's ADDED latency (parent decision, spec text says
    "routing latency"): p95 of the client-measured request latency with the plugin minus p95 of the same workload
    on 2 plugin-off clones of the LiteLLM container (same image, database and deployments, no KeyConnect callback),
    at the same concurrency: <= 10 ms; the same for p99: <= 25 ms. One worker per container (D16): scaling is by
    replicas. The plugin's own strategy + reservation time (`RequestEvent.route_ms`) is reported too."""
    me = kc.user("me", "g")
    for i in range(4):  # the caller's own accounts: no limit, no gift maths in the way of the measurement
        kc.account(f"A{i}", me, "g", used_pct=0.0)
    keys_ = [kc.key(me) for _ in range(25)]  # 4 in flight per key per replica (key limit 8 parallel)

    async def worker(c: httpx.AsyncClient, key: str, n: int, stop: float, lat: list[float] | None, codes) -> None:
        while time.monotonic() < stop:
            t = time.perf_counter()
            try:
                r = await c.post(
                    "/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": kc.model, "messages": [{"role": "user", "content": f"{n} {uuid.uuid4().hex}"}]},
                )
                code = r.status_code
            except httpx.TransportError as e:
                code = type(e).__name__
            if lat is not None:
                lat.append((time.perf_counter() - t) * 1000)
                codes[code] += 1

    async def unblock(stop: float) -> None:
        while time.monotonic() < stop:  # WP-sync's reconcile blocks KcWorld keys every 5 minutes
            for k in keys_:
                kc.admin.post("/key/unblock", json={"key": k})
            await asyncio.sleep(20)

    async def phase(urls: list[str], lat: list[float], codes: Counter, containers: list[str]) -> float:
        limits = httpx.Limits(max_connections=CONC + 10)
        clients = [httpx.AsyncClient(base_url=u, timeout=60, limits=limits) for u in urls]

        def load(stop: float, into: list[float] | None) -> list:
            return [worker(c, keys_[n % 25], n, stop, into, codes) for c in clients for n in range(CONC)]

        try:
            await asyncio.gather(*load(time.monotonic() + 30, None))  # caches and connections warm first
            stop, cpu = time.monotonic() + WINDOW_S, _cpu_ms(containers)
            await asyncio.gather(unblock(stop), *load(stop, lat))
            return (_cpu_ms(containers) - cpu) / len(lat)  # gateway CPU per request
        finally:
            for c in clients:
                await c.aclose()

    on, off, codes_on, codes_off = [], [], Counter(), Counter()
    sec, usec = kc.r.time()  # stream ids are redis-kc's clock: read events after this one
    project = os.environ.get("COMPOSE_PROJECT_NAME", "keyconnect")
    cpu_on = asyncio.run(
        phase([LITELLM["a"], LITELLM["b"]], on, codes_on, [f"{project}-litellm-{s}1" for s in ("", "b-")])
    )
    time.sleep(3)  # last events written
    evs = [RequestEvent.from_fields(f) for _, f in kc.r.xrange(REQUEST_STREAM, min=f"{sec * 1000 + usec // 1000}-0")]
    route = [e.route_ms for e in evs if e.user_id == me and e.route_ms is not None]

    replicas = _plugin_off_replicas(2)
    try:
        for rep in replicas:
            assert wait_until(rep.ready, timeout=400, interval=3), "plugin-off replica did not start"
        cpu_off = asyncio.run(phase([rep.url for rep in replicas], off, codes_off, [rep.name for rep in replicas]))
    finally:
        for rep in replicas:
            rep.stop()

    q_on, q_off = statistics.quantiles(on, n=100), statistics.quantiles(off, n=100)
    q_route = statistics.quantiles(route, n=100)
    added95, added99 = q_on[94] - q_off[94], q_on[98] - q_off[98]
    print(
        f"P110/P207: on {len(on)} {dict(codes_on)} p50 {q_on[49]:.1f} p95 {q_on[94]:.1f} p99 {q_on[98]:.1f} ms; "
        f"off {len(off)} {dict(codes_off)} p50 {q_off[49]:.1f} p95 {q_off[94]:.1f} p99 {q_off[98]:.1f} ms; "
        f"added p95 {added95:.1f} p99 {added99:.1f} ms; CPU/request on {cpu_on:.2f} off {cpu_off:.2f} ms; "
        f"route_ms {len(route)} p50 {q_route[49]:.2f} "
        f"p95 {q_route[94]:.2f} p99 {q_route[98]:.2f} ms"
    )
    assert len(on) >= 1000 and len(off) >= 1000, (len(on), len(off))
    assert codes_on[200] >= 0.99 * len(on) and codes_off[200] >= 0.99 * len(off), (codes_on, codes_off)
    assert added95 <= 10 and added99 <= 25, (added95, added99)
