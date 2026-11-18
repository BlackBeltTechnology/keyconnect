"""L2 (web-security "External fetches are SSRF-guarded": 10.38, 10.39, 10.52, 10.82; gateway-runtime 3.65, 3.66):
time and size caps of the outbound fetches, run inside the slot's keyconnect-api container with its real code
and policies (`fake_provider/fetch_probe.py`: the fake upstream is a raw HTTP server in the container; see its
docstring for the two network seams). Bodies live in memory only (<= 50,000,001 bytes); nothing touches a volume.
"""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest
from kcstack import COMPOSE, ROOT

PROBE = (ROOT / "tests/integration/fake_provider/fetch_probe.py").read_text()


def probe(case: str) -> dict:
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


@pytest.fixture(scope="module")
def results(stack):
    # independent cases in parallel (the two 30 s timeout cases dominate)
    cases = ["fetch_29s", "fetch_31s", "oauth_endless", "usage_at", "usage_over", "oauth_at", "oauth_over"]
    with ThreadPoolExecutor(len(cases)) as pool:
        out = dict(zip(cases, pool.map(probe, cases), strict=True))
    # the catalog and Artificial Analysis cases write rows: one after another
    for case in ("catalog_at", "catalog_over", "aa_at", "aa_over"):
        out[case] = probe(case)
    return out


def test_e395_answer_after_29_s_succeeds_after_31_s_aborted_at_30_s(results):
    # 10.38 (E395)
    ok, late = results["fetch_29s"], results["fetch_31s"]
    assert ok["ok"] and ok["status"] == 200 and 29 <= ok["elapsed_s"] < 30, ok
    assert not late["ok"] and "timeout 30 s" in late["error"] and 30 <= late["elapsed_s"] < 31, late


def test_e396_e1006_catalog_body_at_50_mb_validated_one_byte_more_aborted_last_good_kept(results):
    # 10.39 (E396), 3.65 (E1006: the hourly download's run, `catalog.runtime.run_once`)
    at, over = results["catalog_at"], results["catalog_over"]
    assert at["size"] == 50_000_000 and at["accepted"] and at["model_count"] > 0, at
    assert over["size"] == 50_000_001 and not over["accepted"], over
    assert "body over 50000000 bytes" in over["reason"], over
    assert over["new_version"] is None and over["live_after"] == over["live_before"] is not None, over
    assert any("rejected, last good copy kept" in m for m in over["logged"]), over  # 3.65: failure logged


def test_e3019_e1007_at_cap_bodies_accepted_cap_plus_one_counted_failed(results):
    # 10.52 (E3019), 3.66 (E1007: usage + Artificial Analysis): usage + OAuth 5,000,000;
    # catalog + Artificial Analysis 50,000,000
    assert results["usage_at"]["ok"] and results["oauth_at"]["ok"], results
    for case in ("usage_over", "oauth_over"):
        r = results[case]
        assert not r["ok"] and r["kind"] == "retry" and r["detail"] == "answer too large", r
    assert results["catalog_at"]["accepted"] and not results["catalog_over"]["accepted"]
    assert results["aa_at"] == {"stored": True, "attempted": True, "ok_recorded": True}, results["aa_at"]
    assert results["aa_over"] == {"stored": False, "attempted": True, "ok_recorded": False}, results["aa_over"]


def test_x334_endless_token_body_aborted_at_5_mb_retried_not_needs_login(results):
    # 10.82 (X334): refresh fails as `retry` (WP-accounts' refresh keeps the account and retries; only
    # `invalid_grant` means needs-login), the read stops just past 5,000,000 bytes, memory stays bounded
    r = results["oauth_endless"]
    assert not r["ok"] and r["kind"] == "retry" and r["detail"] == "answer too large", r
    assert r["server_sent"] < 10_000_000, r  # cut off (socket buffers hold a few MB more than was read)
    assert r["rss_growth_kb"] < 64_000, r
