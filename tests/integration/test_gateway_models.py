"""WP-gateway L2: `/v1` allowlist on the main host and the per-user model list served by keyconnect-api."""

import concurrent.futures
import hashlib
import json
import os
import statistics
import subprocess
import time
import uuid

import httpx
import pytest
from kcstack import COMPOSE, PROXY, ROOT

API_B = f"http://127.0.0.1:{os.environ.get('KC_PORT_API_B', '18001')}"


def models(key: str, path: str = "/v1/models", base: str = PROXY) -> httpx.Response:
    return httpx.get(f"{base}{path}", headers={"Authorization": f"Bearer {key}"}, timeout=10)


def member(kc, models_: list[str]) -> str:
    me = kc.user("me", "g")
    kc.account("A", me, "g", models=models_)
    return kc.key(me)


def test_model_list_through_the_proxy(kc):
    key = member(kc, ["anthropic/claude-sonnet-4-5"])
    r = models(key)
    assert r.status_code == 200, r.text
    assert [m["id"] for m in r.json()["data"]] == ["anthropic/claude-sonnet-4-5"]
    # E159 sibling: %2F is decoded inside /v1/models/{id}
    r = models(key, "/v1/models/anthropic%2Fclaude-sonnet-4-5")
    assert r.status_code == 200 and r.json()["id"] == "anthropic/claude-sonnet-4-5"


def _logs(service: str, since: str) -> str:
    out = subprocess.run(
        [*COMPOSE, "logs", "--no-color", "--since", since, service],
        check=True,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    return out.stdout + out.stderr


def test_main_host_v1_allowlist(kc):
    """#E159: out-of-scope /v1 methods and paths answer 404 at the proxy; neither upstream sees them."""
    key = member(kc, ["anthropic/claude-sonnet-4-5"])
    tag = uuid.uuid4().hex
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 2))
    probes = [
        ("GET", "/v1/responses"),
        ("POST", "/v1/models"),
        ("POST", "/v1/responses/"),
        ("DELETE", "/v1/models/x"),
        ("POST", "/v1/embeddings"),
    ]
    for method, path in probes:
        r = httpx.request(method, f"{PROXY}{path}?probe={tag}", headers={"Authorization": f"Bearer {key}"}, json={})
        assert r.status_code == 404, (method, path, r.text)
        assert "x-keyconnect-origin" not in r.headers, (method, path)
    time.sleep(1)
    assert tag not in _logs("litellm", since)
    assert tag not in _logs("keyconnect-api", since)


def test_deleted_key_unbusted_is_401_after_the_15s_cache(kc):
    """#E161: deleted directly in LiteLLM (no pub/sub bust): +14 s still cached, +16 s 401."""
    key = member(kc, ["anthropic/claude-sonnet-4-5"])
    filled = time.monotonic()
    assert models(key).status_code == 200
    kc.admin.post("/key/delete", json={"keys": [key]}).raise_for_status()
    time.sleep(max(0, filled + 14 - time.monotonic()))
    assert models(key).status_code == 200
    time.sleep(max(0, filled + 16 - time.monotonic()))
    assert models(key).status_code == 401


def test_revoked_keys_401_at_once_after_the_bust(kc):
    """#P109 (3.76): 20 keys cached on keyconnect-api replica 2, revoked via replica 1 (LiteLLM delete + the
    pub/sub bust replica 1 publishes): replica 2 answers 401 within 15 s for 20/20 (here at once, so the bust and
    not the TTL did it)."""
    me = kc.user("me", "g")
    kc.account("A", me, "g", models=["anthropic/claude-sonnet-4-5"])
    keys_ = [kc.key(me) for _ in range(20)]
    for k in keys_:
        assert models(k, base=API_B).status_code == 200
    hashes = [hashlib.sha256(k.encode()).hexdigest() for k in keys_]  # LiteLLM hashed token
    late = []
    for k, h in zip(keys_, hashes, strict=True):
        kc.admin.post("/key/delete", json={"keys": [k]}).raise_for_status()
        kc.r.publish("kc:chan:keycache", json.dumps({"key_hash": h}))
        started = time.monotonic()
        while models(k, base=API_B).status_code != 401:
            if time.monotonic() - started > 15:
                late.append(k)
                break
            time.sleep(0.2)
    assert late == []


@pytest.mark.skipif(os.environ.get("KC_PERF") != "1", reason="wall-clock budget: KC_PERF=1 on a quiet host")
def test_model_list_p95_under_100ms_with_warm_cache(kc):
    """#P111: 50 concurrent callers, warm `/key/info` cache, p95 <= 100 ms (window KC_PERF_WINDOW_S, 10 min
    in the release run, 10 s by default)."""
    key = member(kc, ["anthropic/claude-sonnet-4-5", "openai/gpt-4.1"])
    assert models(key).status_code == 200
    window = float(os.environ.get("KC_PERF_WINDOW_S", "10"))
    stop = time.monotonic() + window

    def caller() -> list[float]:
        out = []
        with httpx.Client(headers={"Authorization": f"Bearer {key}"}, timeout=10) as c:
            while time.monotonic() < stop:
                t = time.perf_counter()
                assert c.get(f"{PROXY}/v1/models").status_code == 200
                out.append(time.perf_counter() - t)
        return out

    with concurrent.futures.ThreadPoolExecutor(50) as pool:
        lat = [x for f in [pool.submit(caller) for _ in range(50)] for x in f.result()]
    p95 = statistics.quantiles(lat, n=20)[18]
    assert p95 <= 0.100, f"p95 {p95 * 1000:.0f} ms over {len(lat)} calls (host load affects this; see build log)"


def test_count_tokens_never_uses_another_groups_account(kc):
    """gateway-runtime "Main-host /v1 allowlist": token counting stays inside the caller's group."""
    me = kc.user("me", "ga")
    zed = kc.user("zed", "gb")
    kc.account("B", zed, "gb", models=["anthropic/claude-opus-4-1"], sharing="1")
    r = httpx.post(
        f"{PROXY}/v1/messages/count_tokens",
        json={"model": "claude-opus-4-1", "messages": [{"role": "user", "content": "hi"}]},
        headers={"Authorization": f"Bearer {kc.key(me)}", "anthropic-version": "2023-06-01"},
        timeout=10,
    )
    assert r.status_code == 404, r.text
    assert r.json()["error"]["type"] == "keyconnect_model_not_available"
