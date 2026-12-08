"""L2: gateway-runtime "Replica not ready without the ledger" (3.95, X153).

Replica b is restarted while redis-kc is stopped: its readiness listener (port 4001) answers 503, Caddy's active
health check keeps it out of rotation (0 requests in its access log while replica a serves in degraded mode). Once
redis-kc is back the first copy loads, the probe answers 200 and Caddy sends it traffic again.
"""

import subprocess
import time

import httpx
from kcstack import COMPOSE, LITELLM, PROXY, ROOT, wait_until
from keyconnect_plugin.state import COPY_REFRESH_S

N = 20
INFERENCE = '"POST /v1/chat/completions'


def compose(*args: str, timeout: float = 180) -> subprocess.CompletedProcess:
    return subprocess.run([*COMPOSE, *args], cwd=ROOT, check=False, capture_output=True, text=True, timeout=timeout)


def ready(service: str) -> int:
    """The readiness probe as the compose healthcheck runs it (inside the container, port 4001)."""
    code = (
        "import urllib.request, urllib.error\n"
        "try: print(urllib.request.urlopen('http://127.0.0.1:4001/ready', timeout=3).status)\n"
        "except urllib.error.HTTPError as e: print(e.code)\n"
        "except Exception: print(0)\n"
    )
    p = compose("exec", "-T", service, "python", "-c", code, timeout=30)
    return int(p.stdout.strip() or 0) if p.returncode == 0 else 0


def alive(url: str) -> bool:
    try:
        return httpx.get(f"{url}/health/liveliness", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


def served_by_b(since: float) -> int:
    logs = compose("logs", "--no-log-prefix", "--since", str(int(since)), "litellm-b", timeout=60).stdout
    return logs.count(INFERENCE)


def chat_via_caddy(key: str, model: str) -> int:
    return httpx.post(
        f"{PROXY}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": "hi"}]},
        timeout=60,
    ).status_code


def _signin_ok() -> bool:
    """The sign-in start (rate limit in redis-kc) answers its redirect."""
    try:
        r = httpx.get(f"{PROXY}/api/web/auth/login", follow_redirects=False, timeout=5)
    except httpx.HTTPError:
        return False
    return r.status_code == 302


def test_replica_started_without_the_ledger_gets_no_traffic_until_its_first_copy(kc):
    me = kc.user("me", "g")
    kc.account("A", me, "g")  # own account: replica a keeps serving it in degraded mode
    key = kc.key(me)
    assert ready("litellm") == 200 and ready("litellm-b") == 200
    assert chat_via_caddy(key, kc.model) == 200
    time.sleep(COPY_REFRESH_S + 2)  # replica a's in-memory copy now holds me and A (degraded mode serves from it)
    assert compose("stop", "redis-kc").returncode == 0
    try:
        assert compose("restart", "litellm-b").returncode == 0  # cold start while the ledger is down
        assert wait_until(lambda: alive(LITELLM["b"]), timeout=180)
        assert ready("litellm-b") == 503
        time.sleep(5)  # Caddy's 2 s health interval marks it down
        since = time.time() - 1
        codes = [chat_via_caddy(key, kc.model) for _ in range(N)]
        assert codes == [200] * N, codes  # replica a, degraded, own account
        assert ready("litellm-b") == 503
        assert served_by_b(since) == 0
    finally:
        assert compose("start", "redis-kc").returncode == 0
        # keyconnect-api's redis pools reconnect on use: wait until a redis-backed route answers again, so the
        # next test file does not meet a stale connection (CI: a sign-in 500 right after this file)
        assert wait_until(_signin_ok, timeout=60), "keyconnect-api did not reach redis-kc again"
    t0 = time.monotonic()
    assert wait_until(lambda: ready("litellm-b") == 200, timeout=60)
    print(f"replica b ready {time.monotonic() - t0:.1f} s after redis-kc started")
    time.sleep(5)  # next Caddy health check
    since = time.time() - 1
    codes = [chat_via_caddy(key, kc.model) for _ in range(N)]
    assert codes == [200] * N, codes
    assert served_by_b(since) > 0  # traffic flows to b again
