"""WP-gateway L2 performance: revocation on every LiteLLM replica (P101), one reservation per request id across
replicas (P104). Windows follow the test plan; `KC_PERF_SCALE` (default 1) shrinks counts for a quick local run."""

import concurrent.futures
import os
import threading
import time
import uuid
from collections import Counter

import httpx
from kcstack import LITELLM

SCALE = float(os.environ.get("KC_PERF_SCALE", "1"))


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
