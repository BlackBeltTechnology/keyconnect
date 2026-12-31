"""Conformance (protocol-conformance "Catalog and drift tests", 4.27): for a fixed test caller, every model in its
`/v1/models` list has the same context window, max output, prices and reasoning flag as the cost map registered on
every LiteLLM replica (`/public/litellm_model_cost_map` = the replica's in-process map). A replica that missed the
last reload is simulated by a throwaway clone (`replica.Replica`) started on an older copy of the map (one price
changed, served over HTTP)."""

import json
import subprocess
import uuid

import httpx
import kc_test_containers as kct
from kcstack import IMAGE_TAG, LITELLM, PROJECT, PROXY, wait_until
from replica import Replica

MODELS = ["anthropic/claude-sonnet-4-5", "openai/gpt-5", "deepseek/deepseek-reasoner"]
# /v1/models field -> (cost map field, scale)
FIELDS = {
    "context_window": ("max_input_tokens", 1),
    "max_output_tokens": ("max_output_tokens", 1),
    "input_cost_per_mtok": ("input_cost_per_token", 1_000_000),
    "output_cost_per_mtok": ("output_cost_per_token", 1_000_000),
    "reasoning": ("supports_reasoning", None),
}


def cost_map(base: str) -> dict:
    r = httpx.get(f"{base}/public/litellm_model_cost_map", timeout=60)
    r.raise_for_status()
    return r.json()


def drift(listed: list[dict], replicas: dict[str, dict]) -> list[str]:
    """`<replica> <model> <cost map field>: listed <v> != <v>` for every disagreement (empty = no drift)."""
    out = []
    for m in listed:
        for name, cmap in replicas.items():
            e = cmap.get(m["id"]) or cmap.get(m["id"].split("/", 1)[-1]) or {}
            for field, (key, scale) in FIELDS.items():
                have = e.get(key)
                if scale is None:
                    have = bool(have)
                elif have is not None:
                    have = round(float(have) * scale, 6)
                if m.get(field) != have:
                    out.append(f"{name} {m['id']} {key}: listed {m.get(field)!r} != {have!r}")
    return out


def caller_models(kc) -> list[dict]:
    """The fixed test caller: one member whose group's account serves MODELS."""
    ben = kc.user("ben", "platform")
    kc.account("A", kc.id("ana"), "platform", models=MODELS)
    r = httpx.get(f"{PROXY}/v1/models", headers={"Authorization": f"Bearer {kc.key(ben)}"}, timeout=30)
    assert r.status_code == 200, r.text
    listed = r.json()["data"]
    assert sorted(m["id"] for m in listed) == sorted(MODELS), listed
    assert all(m["context_window"] and m["input_cost_per_mtok"] for m in listed), listed  # catalog models
    return listed


def test_listed_metadata_matches_every_replica(kc):
    # 4.27: both replicas carry the served map -> no drift
    listed = caller_models(kc)
    assert drift(listed, {"litellm-a": cost_map(LITELLM["a"]), "litellm-b": cost_map(LITELLM["b"])}) == []


def test_replica_that_missed_the_reload_is_named(kc, tmp_path):
    # 4.27 (E192): replica 2 missed the last reload (old price for one model) -> the drift test fails naming
    # replica 2, the model and the price field
    listed = caller_models(kc)
    old = cost_map(LITELLM["a"])
    entry = old["claude-sonnet-4-5"]
    entry["input_cost_per_token"] = float(entry["input_cost_per_token"]) * 0.8  # the price before the reload
    if "anthropic/claude-sonnet-4-5" in old:
        old["anthropic/claude-sonnet-4-5"]["input_cost_per_token"] = entry["input_cost_per_token"]
    stale = tmp_path / "map.json"
    stale.write_text(json.dumps(old))
    # LiteLLM's own map is built into its binary: the replica reads the old one over HTTP
    served = f"kc-stale-map-{uuid.uuid4().hex[:6]}"
    run = ["docker", "run", "--rm", "-d", "--name", served, *kct.owned(), "--network", f"{PROJECT}_default"]
    run += ["-v", f"{stale}:/map/map.json:ro", "--entrypoint", "python", f"keyconnect/litellm:{IMAGE_TAG}"]
    subprocess.run([*run, "-m", "http.server", "8099", "-d", "/map"], check=True, capture_output=True, timeout=120)
    replica = Replica(env={"LITELLM_MODEL_COST_MAP_URL": f"http://{served}:8099/map.json"})
    try:
        assert wait_until(replica.ready, timeout=400, interval=3), "stale replica did not start"
        replicas = {"litellm-a": cost_map(LITELLM["a"]), "replica-2": cost_map(replica.url)}
    finally:
        replica.stop()
        subprocess.run(["docker", "rm", "-f", served], capture_output=True, check=False, timeout=60)
    found = drift(listed, replicas)
    assert len(found) == 1, found
    assert found[0].startswith("replica-2 anthropic/claude-sonnet-4-5 input_cost_per_token:"), found
