"""Static checks of the GitHub workflows: signing secrets only in the release workflow's protected environment
(13.36), live conformance secrets only behind `conformance-live` with retries (13.43), release on tags only."""

import re
import subprocess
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


def test_release_runs_recorded_and_live_conformance_before_publishing():
    """4.23/4.30 (E188, X121): on a release tag the recorded suite (output-drop tests included) and the live suite
    run before any image or installer is published; a failed live suite blocks `images` and `publish`."""
    jobs = load("release.yml")["jobs"]
    recorded, live = jobs["conformance"], jobs["conformance-live"]
    assert "pytest tests/conformance" in yaml.safe_dump(recorded)
    assert "KC_CONFORMANCE_LIVE" not in yaml.safe_dump(recorded) and "secrets." not in yaml.safe_dump(recorded)
    assert "KC_CONFORMANCE_LIVE=1" in yaml.safe_dump(live) and "--reruns 2" in yaml.safe_dump(live)
    assert live["environment"] == "conformance-live"
    assert live_step_env(live)["KC_LIVE_CLAUDE_OAT"] == "${{ secrets.KC_LIVE_CLAUDE_OAT }}"
    for publish in ("images", "publish"):
        assert {"conformance", "conformance-live"} <= set(jobs[publish]["needs"]), publish


def live_step_env(job: dict) -> dict:
    (step,) = [s for s in job["steps"] if "KC_CONFORMANCE_LIVE=1" in s.get("run", "")]
    return step.get("env", {})


def test_live_secrets_never_reach_fork_pull_requests():
    """4.31/13.43 (X122, X435): live account secrets exist only in jobs of the protected `conformance-live`
    environment, are mapped only into the live pytest step, and the PR-triggered live job never starts for a fork."""
    for f in WORKFLOWS.glob("*.yml"):
        for name, job in yaml.safe_load(f.read_text())["jobs"].items():
            if "secrets.KC_LIVE_" in yaml.safe_dump(job):
                assert job.get("environment") == "conformance-live", (f.name, name)
                holders = [s for s in job["steps"] if "secrets.KC_LIVE_" in yaml.safe_dump(s)]
                assert all("KC_CONFORMANCE_LIVE=1" in s.get("run", "") for s in holders), (f.name, name)
    job = load("conformance-live.yml")["jobs"]["live"]
    guard = job["if"].replace(" ", "")
    assert guard == (
        "github.event_name!='pull_request'||github.event.pull_request.head.repo.full_name==github.repository"
    )
    assert live_step_env(job)["KC_LIVE_CLAUDE_OAT"] == "${{ secrets.KC_LIVE_CLAUDE_OAT }}"


FLAKY = """
import pathlib
import pytest

@pytest.mark.parametrize("failures", [1, 2, 3], ids=["fail-pass", "fail-fail-pass", "fail-fail-fail"])
def test_live(failures):
    count = pathlib.Path(__file__).with_name(f"runs-{failures}")
    n = int(count.read_text()) if count.exists() else 0
    count.write_text(str(n + 1))
    assert n >= failures, "provider flake"
"""


def test_live_flake_policy_retries_twice(tmp_path):
    """13.43 (X435): with the live job's `--reruns 2` a fail-pass and a fail-fail-pass test pass, fail-fail-fail
    fails (the run fails)."""
    (tmp_path / "test_flaky.py").write_text(FLAKY)
    cmd = "uv run --no-project --with pytest --with pytest-rerunfailures pytest -p no:cacheprovider -rA --reruns 2"
    out = subprocess.run(
        [*cmd.split(), str(tmp_path)], check=False, capture_output=True, text=True, cwd=tmp_path, timeout=300
    )
    assert out.returncode == 1, out.stdout + out.stderr
    for case, result in (("fail-pass", "PASSED"), ("fail-fail-pass", "PASSED"), ("fail-fail-fail", "FAILED")):
        assert re.search(rf"^{result} .*\[{case}\]", out.stdout, re.M), (case, out.stdout)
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


USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(\S+)(.*)$")


def test_every_third_party_action_is_pinned_to_a_commit_sha():
    """Security review 14.2 M7: a moved tag or branch must not run code in a job (signing secrets, packages:
    write). Every `uses:` is `owner/repo[/path]@<40-hex sha>` with the tag named in a comment; local `./` ok."""
    bad = []
    for f in sorted(WORKFLOWS.glob("*.y*ml")):
        for n, line in enumerate(f.read_text().splitlines(), 1):
            m = USES.match(line)
            if not m or m.group(1).startswith("./"):
                continue
            ref, comment = m.group(1), m.group(2)
            if not re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref) or not re.search(r"#\s*\S", comment):
                bad.append(f"{f.name}:{n}: {line.strip()}")
    assert not bad, bad


def test_desktop_build_refuses_an_empty_updater_pubkey():
    """Security review 14.2 L9: a missing `TAURI_UPDATER_PUBKEY` variable fails the build instead of shipping apps
    that can never self-update."""
    job = load("release.yml")["jobs"]["desktop"]
    build = next(s for s in job["steps"] if "tauri build" in s.get("run", ""))
    run = build["run"]
    assert "UPDATER_PUBKEY" in build["env"]
    check = run.index('test -n "$UPDATER_PUBKEY"')
    assert check < run.index("tauri build")
