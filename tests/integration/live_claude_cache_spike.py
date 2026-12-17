"""Live acceptance helper for change fix-claude-prompt-caching (not collected by pytest): a Claude account with the pi login's OAuth token on the slot-1 stack, a KeyConnect key, printed
for pi in the spike container. Token read from the container's auth.json, never printed or written elsewhere.
Usage: eval "$(ops/test-stack.sh env 1)"; uv run python tests/integration/spike_drain.py setup|teardown"""

import json
import os
import subprocess
import sys

import httpx
from kcfixtures import KcWorld, _env
from kcstack import LITELLM

STATE = "/tmp/kc-spike/logs/world.json"


def oat() -> str:
    raw = subprocess.run(
        ["docker", "exec", "kc-spike-pi", "cat", "/root/.pi/agent/auth.json"], capture_output=True, check=True
    ).stdout
    a = json.loads(raw)["anthropic"]
    return a.get("access") or a.get("key")


def admin() -> httpx.Client:
    return httpx.Client(
        base_url=LITELLM["a"], headers={"Authorization": f"Bearer {_env()['LITELLM_MASTER_KEY']}"}, timeout=30
    )


if sys.argv[1] == "setup":
    w = KcWorld(admin())
    ben = w.user("ben", "platform")
    w.account(
        "C",
        w.id("ana"),
        "platform",
        family="anthropic",
        provider="anthropic",
        models=["anthropic/claude-haiku-4-5"],
        model_name="anthropic/*",
        litellm_params={"model": "anthropic/*", "api_key": oat()},
    )
    key = w.key(ben)
    json.dump(
        {"tag": w.tag, "deployments": w._deployments, "keys": w._keys, "redis": sorted(w._redis_keys)},
        open(STATE, "w"),
    )
    os.chmod(STATE, 0o600)
    print(key)
else:
    s = json.load(open(STATE))
    w = KcWorld(admin())
    w._deployments, w._keys, w._redis_keys = s["deployments"], s["keys"], set(s["redis"])
    w.close()
    os.remove(STATE)
    print("removed")
