"""L2 X419 (13.28): the master key stays internal through failures. LiteLLM restarted while Postgres is down,
a rejected config reload, then normal traffic: no container log holds the key or its base64 form, and only
`litellm` and `keyconnect-api` carry it in their environment (`docker inspect`). Restores what it stops."""

import base64
import subprocess
import time

import httpx
import test_websec_masterkey
from kcstack import COMPOSE, LITELLM, PROXY, ROOT


def compose(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run([*COMPOSE, *args], cwd=ROOT, capture_output=True, text=True, check=check)


def test_master_key_never_logged_through_failures(kc, master_key):
    since = int(time.time()) - 1
    compose("stop", "postgres")
    try:
        compose("restart", "litellm")
        time.sleep(20)  # LiteLLM starts, fails to reach its database, logs whatever it logs
    finally:
        # Postgres healthy first; LiteLLM exits when its database is gone at start (the restart policy brings it
        # back), so restart it once the database answers instead of catching it mid-restart
        compose("up", "-d", "--wait", "postgres")
        compose("restart", "litellm")
        compose("up", "-d", "--wait", "litellm", "keyconnect-api")
    r = httpx.post(
        f"{LITELLM['a']}/config/update",
        headers={"Authorization": f"Bearer {master_key}"},
        json={"general_settings": {"master_key": 42, "database_url": ["bad"]}, "router_settings": "bad"},
        timeout=30,
    )
    assert r.status_code >= 400, r.text[:200]
    me = kc.user("mk", "g")
    kc.account("A", me, "g")
    key = kc.key(me)
    for _ in range(3):
        r = httpx.post(
            f"{PROXY}/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": kc.model, "messages": [{"role": "user", "content": "hi"}]},
            timeout=60,
        )
        assert r.status_code == 200, r.text[:300]
    logs = compose("logs", "--no-color", "--since", str(since)).stdout
    logs += compose("logs", "--no-color", "--since", str(since)).stderr
    assert "litellm" in logs  # the logs were read
    b64 = base64.b64encode(master_key.encode()).decode().rstrip("=")
    assert master_key not in logs and b64 not in logs
    test_websec_masterkey.test_master_key_only_where_needed(master_key)
