"""L2 (5.4, KeyConnect half): LiteLLM's response cache cannot be turned off at runtime once an admin enables it
(`litellm_settings.cache` or `/cache/settings`); the plugin sends `cache: {no-cache, no-store}` on every request, so
two identical requests both reach the provider even on a replica with the cache on. The replica is a throwaway clone
of the slot's LiteLLM (`docker run --rm`, no volumes) whose config adds an in-memory response cache.
"""

import subprocess
import sys

import httpx
import yaml
from kcstack import ROOT, wait_until

sys.path.insert(0, str(ROOT / "tests/conformance"))
from replica import SOURCE, Replica

CONFIG = "/app/keyconnect-config.yaml"


def test_identical_requests_never_answered_from_litellms_cache(kc, fake, master_key, tmp_path):
    ben = kc.user("ben", "platform")
    aid = kc.account("A", kc.id("ana"), "platform")
    key = kc.key(ben)
    cfg = yaml.safe_load(
        subprocess.run(["docker", "exec", SOURCE, "cat", CONFIG], capture_output=True, check=True).stdout
    )
    cfg["litellm_settings"] |= {"cache": True, "cache_params": {"type": "local"}}
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg))
    tmp_path.chmod(0o755)
    (tmp_path / "config.yaml").chmod(0o644)
    replica = Replica(files={str(tmp_path / "config.yaml"): CONFIG})
    try:
        assert wait_until(replica.ready, timeout=400, interval=3), "cache replica did not start"
        auth = {"Authorization": f"Bearer {key}"}
        ping = httpx.get(f"{replica.url}/cache/ping", headers={"Authorization": f"Bearer {master_key}"}, timeout=10)
        assert ping.status_code == 200 and ping.json().get("cache_type") == "local", ping.text  # the cache is on
        assert wait_until(  # the replica loads the kc world's deployment from the database
            lambda: kc.model in httpx.get(f"{replica.url}/v1/models", headers=auth, timeout=10).text, 120, 3
        )
        fake.reset()
        body = {"model": kc.model, "messages": [{"role": "user", "content": "same question"}]}
        for _ in range(2):
            r = httpx.post(f"{replica.url}/v1/chat/completions", headers=auth, json=body, timeout=60)
            assert r.status_code == 200, r.text
    finally:
        replica.stop()
    calls = [x for x in fake.requests() if x["body"].get("model") == aid]
    assert len(calls) == 2, calls  # both answered by the provider, none from LiteLLM's cache
