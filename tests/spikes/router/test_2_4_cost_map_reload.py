"""Spike 2.4: /reload/model_cost_map is per process (two replicas).

The spike-map service serves tests/spikes/router/.map/map.json at LITELLM_MODEL_COST_MAP_URL for both replicas;
`kc_map_version.kc_version` (written by mapgen.write_map) tells which copy a replica holds
(read through LiteLLM's /public/litellm_model_cost_map, which returns that process's litellm.model_cost).
"""

import time
import uuid

import httpx
import pytest
from kcstack import LITELLM
from mapgen import write_map
from routerlib import poll, reload_map

pytestmark = pytest.mark.spike


def version(replica: str) -> str | None:
    r = httpx.get(f"{LITELLM[replica]}/public/litellm_model_cost_map", timeout=30)
    r.raise_for_status()
    return (r.json().get("kc_map_version") or {}).get("kc_version")


def test_reload_is_per_process_then_spreads_by_db_poll(litellm_admin):
    v = f"spike-{uuid.uuid4().hex[:6]}"
    write_map(version=v)
    old = {rep: version(rep) for rep in "ab"}
    assert all(o != v for o in old.values())

    retries = reload_map(litellm_admin, "a")
    t0 = time.monotonic()
    now = {rep: version(rep) for rep in "ab"}
    print(f"\n2.4 reload on A only (502 retries: {retries}): A={now['a']} B={now['b']} (new={v})")
    assert now["a"] == v  # this process reloaded at once
    assert now["b"] == old["b"]  # the other process did not

    # LiteLLM also records a reload revision in its DB; other pods pick it up on their periodic job
    spread, _ = poll(lambda: version("b") == v, timeout=75, interval=0.5)
    print(f"    B picked it up by itself: {bool(spread)} after {time.monotonic() - t0:.1f}s")


def test_reload_on_every_replica_is_immediate(litellm_admin):
    v = f"spike-{uuid.uuid4().hex[:6]}"
    write_map(version=v)
    for rep in "ab":
        reload_map(litellm_admin, rep)
    assert {rep: version(rep) for rep in "ab"} == {"a": v, "b": v}


def test_failed_fetch_keeps_the_current_map(litellm_admin, tmp_path):
    """A map URL that answers garbage must not wipe the loaded map (D3: last good copy kept)."""
    import pathlib

    mp = pathlib.Path(__file__).parent / ".map" / "map.json"
    keep = mp.read_bytes()
    before = version("a")
    try:
        mp.write_text("{not json")
        r = litellm_admin["a"].post("/reload/model_cost_map")
        print(f"\n2.4 broken map: HTTP {r.status_code} {r.text[:160]}")
        assert r.status_code >= 400
        assert version("a") == before
    finally:
        mp.write_bytes(keep)
