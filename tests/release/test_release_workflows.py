"""Static checks of the GitHub workflows: signing secrets only in the release workflow's protected environment
(13.36), live conformance secrets only behind `conformance-live` with retries (13.43), release on tags only."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
SIGNING = re.compile(r"secrets\.(APPLE_\w+|WINDOWS_\w+|GPG_\w+|TAURI_SIGNING_\w+|COSIGN_\w+)")


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text())


def triggers(wf: dict) -> dict:
    return wf.get("on") or wf.get(True)  # PyYAML reads the key `on` as True


def test_signing_secrets_only_in_release_environment():
    for f in WORKFLOWS.glob("*.yml"):
        wf = yaml.safe_load(f.read_text())
        for name, job in wf["jobs"].items():
            uses_signing = bool(SIGNING.search(yaml.safe_dump(job)))
            signs_images = "cosign sign" in yaml.safe_dump(job)
            if uses_signing or signs_images:
                assert f.name == "release.yml", (f.name, name)
                assert job.get("environment") == "release", name


def test_release_runs_only_on_version_tags():
    on = triggers(load("release.yml"))
    assert set(on) == {"push"} and set(on["push"]) == {"tags"}


def test_pull_request_workflows_have_no_signing_or_id_token():
    for f in ("ci.yml", "conformance-live.yml"):
        text = (WORKFLOWS / f).read_text()
        assert not SIGNING.search(text) and "id-token" not in text, f
        assert "pull_request_target" not in text, f  # fork PRs never get repository secrets


def test_live_conformance_behind_protected_environment_with_retries():
    wf = load("conformance-live.yml")
    for job in wf["jobs"].values():
        assert job["environment"] == "conformance-live"
    assert "--reruns 2" in (WORKFLOWS / "conformance-live.yml").read_text()


def test_restore_drill_monthly_and_alerts():
    wf = load("restore-drill.yml")
    assert triggers(wf)["schedule"][0]["cron"].split()[2:4] == ["1", "*"]
    assert wf["jobs"]["alert"]["if"] == "failure()"
    assert "ops/restore-check.sh" in yaml.safe_dump(wf["jobs"]["drill"])


def test_nothing_published_before_the_set_check_and_audit():
    jobs = load("release.yml")["jobs"]
    assert {"audit", "sign-set"} <= set(jobs["images"]["needs"])
    assert "check_release_set.py" in yaml.safe_dump(jobs["sign-set"])
    assert "push" not in yaml.safe_dump(jobs["sign-set"]).replace("--pinentry", "")
    assert {"images", "sign-set"} <= set(jobs["publish"]["needs"])
    steps = [s.get("name", "") for s in jobs["images"]["steps"]]
    assert steps.index("LiteLLM files unchanged by the plugin") < steps.index("Build and push amd64 + arm64")


def test_desktop_verification_split():
    """12.39: every OS build reports build, signing, scan and startup smoke; publishing waits on the per-OS
    checklist approval (protected environment `desktop-checklist`)."""
    jobs = load("release.yml")["jobs"]
    desktop = jobs["desktop"]
    assert len(desktop["strategy"]["matrix"]["include"]) == 5
    steps = {s.get("id"): s for s in desktop["steps"] if s.get("id")}
    assert "client/scripts/scan-binary.sh" in steps["scan"]["run"]
    assert "client/scripts/startup-smoke.sh" in steps["smoke"]["run"]
    assert steps["smoke"]["if"] == "always() && steps.build.outcome == 'success'"  # also after a failed scan
    report = desktop["steps"][-1]
    assert report["if"] == "always()" and "GITHUB_STEP_SUMMARY" in report["run"]
    for step in ("build", "scan", "smoke"):
        assert f"steps.{step}.outcome" in yaml.safe_dump(report)
    gate = jobs["desktop-checklist"]
    assert gate["environment"] == "desktop-checklist" and "desktop" in gate["needs"]
    assert "desktop-checklist" in jobs["publish"]["needs"] and "desktop-checklist" in jobs["images"]["needs"]
    assert "RELEASE-CHECKLIST.md" in yaml.safe_dump(gate)


def test_previous_release_api_runs_on_the_new_schema():
    """13.18 (E498): the `stack` job starts the previous release's keyconnect-api on the schema this build migrated
    and reruns the smoke suite (the script itself is L2 `test_release_compat.py`); tags are fetched, ghcr is
    readable, and no earlier tag means an explicit skip notice, not a silent pass."""
    job = load("ci.yml")["jobs"]["stack"]
    assert job["permissions"] == {"contents": "read", "packages": "read"}
    assert job["steps"][0]["with"]["fetch-depth"] == 0
    names = [s.get("name", "") for s in job["steps"]]
    step = job["steps"][names.index("Previous release keyconnect-api on this schema (expand/contract)")]
    assert names.index("L2 integration") < names.index(step["name"]) < names.index("L3 e2e")
    assert ".github/scripts/previous-api-compat.sh" in step["run"] and "::notice::" in step["run"]
    assert step["env"]["API_REPO"] == "ghcr.io/${{ github.repository_owner }}/keyconnect-api"
