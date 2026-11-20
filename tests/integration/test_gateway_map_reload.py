"""L2 (gateway-runtime "Model map reload reaches every replica": 3.90 / X116, 3.96 / X154): a catalog change reloads
the served map on every LiteLLM replica; replica 2 failing its reload is retried. Runs inside the slot's
keyconnect-api container with the real code (`fake_provider/catalog_probe.py`: the HTTP transport answers 500 to
replica 2's reload, everything else reaches the real replicas; the live map is restored afterwards).
Also "Catalog first run and operator override" (3.68 / E1009).
"""

import itertools
import json
import subprocess

from kcstack import COMPOSE, ROOT, other_api_replicas_paused

PROBE = (ROOT / "tests/integration/fake_provider/catalog_probe.py").read_text()


def probe(case: str) -> dict:
    with other_api_replicas_paused():  # api-b's own reconcile would reload replica 2 between the probe's tries
        p = subprocess.run(
            [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-", case],
            cwd=ROOT,
            input=PROBE,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_x116_reload_500_once_on_replica_2_is_retried_and_both_replicas_load_the_map(stack):
    out = probe("once")
    one, two = out["replicas"]
    assert out["lagging"] == [] and out["versions"] == [out["new"], out["new"]], out
    # retried on replica 2: the retry reloads it, or finds it already on the new map (LiteLLM replicas also pick
    # up a cost-map reload done on another replica through their shared database) and stops there
    assert [st for ip, _, st in out["reloads"] if ip == two] in ([500, 200], [500]), out
    assert [st for ip, _, st in out["reloads"] if ip == one] == [200], out
    assert out["warnings"] and not out["drift_open"], out  # failure logged, no alert
    assert out["restored"], out


def test_x154_reload_500_every_time_retries_3_times_10_s_apart_then_alerts_and_next_reconcile_retries(stack):
    out = probe("always")
    two = out["replicas"][-1]
    tries = [at for ip, at, _ in out["reloads"] if ip == two]
    assert len(tries) == 4, out  # 1 + 3 retries
    gaps = [b - a for a, b in itertools.pairwise(tries)]
    assert all(9.5 <= g <= 13 for g in gaps), gaps
    assert out["lagging"] == [two] and out["drift_open"], out  # operator alert (reconcile drift)
    assert len(out["warnings"]) >= 4, out
    assert out["next_lagging"] == [] and out["next_versions"] == [out["new"]] * 2, out  # the next run reloads it
    assert not out["next_drift_open"], out
    assert out["restored"], out


def test_e1009_first_run_999_models_rejected_base_map_served_alert_then_1000_accepted(stack):
    # 3.68: a new deployment (no accepted copy; the probe runs in a rolled-back transaction)
    out = probe("first_run")
    assert out["new_999"] is None, out
    a = out["after_999"]
    assert not a["accepted"] and "1000" in (a["reason"] or "") and a["alert"]["first_run"], out  # operator alert
    assert out["base_map_version"] and out["base_map_models"], out  # base map with kc_map_version served
    assert out["new_1000"], out
    b = out["after_1000"]
    assert b["accepted"] and b["count"] == 1000 and b["alert"] is None, out  # the baseline; alert resolved
