"""Spike 2.12: custom key prefix `sk-kc-`, /key/block + /key/unblock, /key/update team moves and
key-cache busting across both LiteLLM replicas (a, b), measured on LiteLLM 1.109.1.
"""

import hashlib
import secrets
import subprocess
import time
import uuid

import httpx
import pytest
from kcstack import COMPOSE, FAKE_INTERNAL, LITELLM, ROOT, wait_until

pytestmark = pytest.mark.spike

POLL = 0.05


def _chat(replica: str, key: str, model: str) -> int:
    r = httpx.post(
        f"{LITELLM[replica]}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": "hi"}]},
        timeout=30,
    )
    return r.status_code


def _measure(predicate, timeout: float = 90) -> float | None:
    """Seconds until predicate() holds, polling every POLL s; None on timeout."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if predicate():
            return round(time.monotonic() - t0, 3)
        time.sleep(POLL)
    return None


@pytest.fixture
def env(litellm_admin, fake):
    """Two fake deployments (m1, m2) and two teams (t1 -> m1 only, t2 -> m2 only), visible on both replicas."""
    a = litellm_admin["a"]
    tag = uuid.uuid4().hex[:8]
    m1, m2 = f"spike-m1-{tag}", f"spike-m2-{tag}"
    for m in (m1, m2):
        a.post(
            "/model/new",
            json={
                "model_name": m,
                "litellm_params": {"model": f"openai/{m}", "api_base": FAKE_INTERNAL, "api_key": "fake"},
                "model_info": {"id": m},
            },
        ).raise_for_status()
    t1 = a.post("/team/new", json={"team_alias": f"spike-t1-{tag}", "models": [m1]}).json()["team_id"]
    t2 = a.post("/team/new", json={"team_alias": f"spike-t2-{tag}", "models": [m2]}).json()["team_id"]
    probe = a.post("/key/generate", json={"team_id": t1}).json()["key"]
    # deployments are written on A; wait until B routes them too
    assert wait_until(lambda: _chat("b", probe, m1) == 200, timeout=60), "replica b never saw the deployment"
    yield {"a": a, "m1": m1, "m2": m2, "t1": t1, "t2": t2}
    a.post("/key/delete", json={"keys": [probe]})
    a.post("/team/delete", json={"team_ids": [t1, t2]})
    for m in (m1, m2):
        a.post("/model/delete", json={"id": m})


def test_custom_key_prefix(env):
    a = env["a"]
    key = "sk-kc-" + secrets.token_urlsafe(24)
    r = a.post("/key/generate", json={"key": key, "team_id": env["t1"], "metadata": {"kc_user": "spike"}})
    print(f"\n[custom key] generate status={r.status_code} returned_prefix={r.json().get('key', '')[:6]}")
    assert r.status_code == 200, r.text
    assert r.json()["key"] == key
    assert _chat("a", key, env["m1"]) == 200
    assert _chat("b", key, env["m1"]) == 200
    # a non-`sk-` custom value is refused
    bad = a.post("/key/generate", json={"key": "kc-" + secrets.token_urlsafe(8), "team_id": env["t1"]})
    print(f"[custom key] non-sk value status={bad.status_code} body={bad.text[:160]}")
    assert bad.status_code == 400
    # the same value cannot be issued twice (re-issue with same secret needs delete first)
    dup = a.post("/key/generate", json={"key": key, "team_id": env["t2"]})
    info = a.get("/key/info", params={"key": key}).json()["info"]
    print(
        f"[custom key] duplicate value status={dup.status_code} response team={dup.json().get('team_id') == env['t2']}"
        f" stored team is t1={info['team_id'] == env['t1']} m1 on b={_chat('b', key, env['m1'])}"
        f" m2 on b={_chat('b', key, env['m2'])}"
    )
    # LiteLLM upserts with update={} : a duplicate value answers 200 but the stored key is unchanged
    assert info["team_id"] == env["t1"]
    a.post("/key/delete", json={"keys": [key]}).raise_for_status()
    again = a.post("/key/generate", json={"key": key, "team_id": env["t2"]})
    print(f"[custom key] re-issue same value after delete status={again.status_code}")
    assert again.status_code == 200
    assert _chat("b", key, env["m2"]) == 200
    a.post("/key/delete", json={"keys": [key]})


def test_block_unblock_both_replicas(env):
    a = env["a"]
    key = "sk-kc-" + secrets.token_urlsafe(24)
    a.post("/key/generate", json={"key": key, "team_id": env["t1"]}).raise_for_status()
    # warm the key cache on both replicas
    assert _chat("a", key, env["m1"]) == 200
    assert _chat("b", key, env["m1"]) == 200

    r = a.post("/key/block", json={"key": key})
    assert r.status_code == 200, r.text
    blocked_a = _measure(lambda: _chat("a", key, env["m1"]) != 200)
    blocked_b = _measure(lambda: _chat("b", key, env["m1"]) != 200)
    status_b = _chat("b", key, env["m1"])
    print(f"\n[block] effective on a after {blocked_a}s, on b after {blocked_b}s (b status {status_b})")
    assert blocked_a is not None and blocked_b is not None

    r = a.post("/key/unblock", json={"key": key})
    assert r.status_code == 200, r.text
    unblocked_a = _measure(lambda: _chat("a", key, env["m1"]) == 200)
    unblocked_b = _measure(lambda: _chat("b", key, env["m1"]) == 200)
    print(f"[unblock] effective on a after {unblocked_a}s, on b after {unblocked_b}s")
    assert unblocked_a is not None and unblocked_b is not None
    a.post("/key/delete", json={"keys": [key]})


def test_block_issued_on_b_reaches_a(env):
    """Symmetric direction: the replica that did not process the block call."""
    a = env["a"]
    b = httpx.Client(base_url=LITELLM["b"], headers=a.headers, timeout=30)
    key = "sk-kc-" + secrets.token_urlsafe(24)
    a.post("/key/generate", json={"key": key, "team_id": env["t1"]}).raise_for_status()
    assert _chat("a", key, env["m1"]) == 200 and _chat("b", key, env["m1"]) == 200
    b.post("/key/block", json={"key": key}).raise_for_status()
    t_a = _measure(lambda: _chat("a", key, env["m1"]) != 200)
    print(f"\n[block via b] effective on a after {t_a}s")
    assert t_a is not None
    a.post("/key/delete", json={"keys": [key]})


def test_delete_both_replicas(env):
    """Revocation path of the design: /key/delete on a, measured on b (the replica that did not process it)."""
    a = env["a"]
    key = "sk-kc-" + secrets.token_urlsafe(24)
    a.post("/key/generate", json={"key": key, "team_id": env["t1"]}).raise_for_status()
    assert _chat("a", key, env["m1"]) == 200 and _chat("b", key, env["m1"]) == 200
    a.post("/key/delete", json={"keys": [key]}).raise_for_status()
    t_b = _measure(lambda: _chat("b", key, env["m1"]) != 200)
    print(f"\n[delete] effective on b after {t_b}s (b status {_chat('b', key, env['m1'])})")
    assert t_b is not None


def test_db_write_without_endpoint_is_cached(env):
    """Control: a block written straight to the DB (no endpoint, so no cache eviction or pub/sub) is
    only seen after the in-memory key cache TTL (default 60 s). Proves the instant results above come
    from LiteLLM's own eviction broadcast, not from an uncached lookup."""
    a = env["a"]
    key = "sk-kc-" + secrets.token_urlsafe(24)
    a.post("/key/generate", json={"key": key, "team_id": env["t1"]}).raise_for_status()
    assert _chat("a", key, env["m1"]) == 200 and _chat("b", key, env["m1"]) == 200
    hashed = hashlib.sha256(key.encode()).hexdigest()
    sql = f"UPDATE \"LiteLLM_VerificationToken\" SET blocked = true WHERE token = '{hashed}';"
    r = subprocess.run(
        [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "litellm", "-d", "litellm", "-c", sql],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert "UPDATE 1" in r.stdout, r.stdout + r.stderr
    t0 = time.monotonic()
    t_a = _measure(lambda: _chat("a", key, env["m1"]) != 200, timeout=150)
    t_b = _measure(lambda: _chat("b", key, env["m1"]) != 200, timeout=150)
    print(
        f"\n[db-only block] seen on a after {t_a}s, on b after {round(time.monotonic() - t0, 3)}s total (b wait {t_b}s)"
    )
    assert t_a is not None and t_a > 5  # stale for a while: the key object is served from cache
    a.post("/key/delete", json={"keys": [key]})


def test_team_move_both_replicas(env):
    a = env["a"]
    key = "sk-kc-" + secrets.token_urlsafe(24)
    a.post(
        "/key/generate", json={"key": key, "team_id": env["t1"], "metadata": {"kc_user": "spike"}}
    ).raise_for_status()
    # warm: t1 may use m1, not m2
    for rep in ("a", "b"):
        assert _chat(rep, key, env["m1"]) == 200
        assert _chat(rep, key, env["m2"]) != 200

    r = a.post("/key/update", json={"key": key, "team_id": env["t2"]})
    print(f"\n[team move] /key/update status={r.status_code} team_id={r.json().get('team_id')}")
    assert r.status_code == 200, r.text
    info = a.get("/key/info", params={"key": key}).json()["info"]
    print(f"[team move] key/info team_id={info['team_id']} metadata={info.get('metadata')}")
    assert info["team_id"] == env["t2"]
    moved_a = _measure(lambda: _chat("a", key, env["m2"]) == 200 and _chat("a", key, env["m1"]) != 200)
    moved_b = _measure(lambda: _chat("b", key, env["m2"]) == 200 and _chat("b", key, env["m1"]) != 200)
    print(f"[team move] effective on a after {moved_a}s, on b after {moved_b}s")
    assert moved_a is not None and moved_b is not None
    a.post("/key/delete", json={"keys": [key]})
