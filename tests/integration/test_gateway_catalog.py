"""WP-gateway L2: LiteLLM boots only on the served model map, and every replica runs the live map
(gateway-runtime "LiteLLM starts only with the served map", "Model map reload reaches every replica")."""

import json
import os
import subprocess
import uuid

import httpx
from kcstack import COMPOSE, LITELLM, ROOT, wait_until

API = f"http://127.0.0.1:{os.environ.get('KC_PORT_API', '18000')}"


def live_version() -> str:
    r = httpx.get(f"{API}/internal/model-cost-map.json", timeout=30)
    r.raise_for_status()
    return r.json()["kc_map_version"]["kc_version"]


def replica_version(base: str) -> str | None:
    r = httpx.get(f"{base}/public/litellm_model_cost_map", timeout=30)
    return (r.json().get("kc_map_version") or {}).get("kc_version") if r.status_code == 200 else None


def test_bundled_map_stops_litellm():
    """3.42: LITELLM_LOCAL_MODEL_COST_MAP=True forces the bundled map; the plugin raises, LiteLLM exits non-zero."""
    run = [*COMPOSE, "run", "--rm", "--no-deps", "-T", "-e", "LITELLM_LOCAL_MODEL_COST_MAP=True", "litellm"]
    p = subprocess.run(run, cwd=ROOT, check=False, capture_output=True, text=True, timeout=300)
    assert p.returncode != 0
    assert "served model map is missing" in p.stdout + p.stderr


def test_every_replica_reports_the_live_version():
    v = live_version()
    assert replica_version(LITELLM["a"]) == v
    assert replica_version(LITELLM["b"]) == v


def test_new_replica_loads_the_live_version():
    """3.43: a replica started after the map went live reports the live `kc_map_version` once ready."""
    v = live_version()
    name = f"kc-replica-{uuid.uuid4().hex[:8]}"
    subprocess.run([*COMPOSE, "run", "-d", "--no-deps", "--name", name, "litellm"], cwd=ROOT, check=True, timeout=120)
    probe = (
        "import json,urllib.request as u;"
        "print(json.load(u.urlopen('http://127.0.0.1:4000/public/litellm_model_cost_map'))"
        "['kc_map_version']['kc_version'])"
    )
    seen: list[str] = []

    def reported() -> bool:
        p = subprocess.run(["docker", "exec", name, "python", "-c", probe], check=False, capture_output=True, text=True)
        if p.returncode == 0:
            seen.append(p.stdout.strip())
        return bool(seen)

    try:
        assert wait_until(reported, timeout=240, interval=3), "the new replica never became ready"
        assert seen[0] == v, json.dumps({"replica": seen[0], "live": v})
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)
