"""Conformance gates in the GitHub workflows (protocol-conformance "Conformance suite gates every release and LiteLLM
update", "Output-side drop tests gate releases", "Live suite accounts and flake policy"). No stack: the workflow
files are read and the job graph checked. `.github/**` is WP-release's."""

import json
import pathlib
import re

import yaml

WORKFLOWS = pathlib.Path(__file__).parents[2] / ".github" / "workflows"
OUTPUT_DROP = "tests/conformance"  # test_output_items.py (+ empty-output guard) run with the recorded suite


def load(name: str) -> dict:
    doc = yaml.safe_load((WORKFLOWS / name).read_text())
    doc["on"] = doc.pop(True, doc.get("on"))  # YAML 1.1 reads the bare key `on` as True
    return doc


def runs(job: dict) -> str:
    return "\n".join(str(s.get("run", "")) for s in job.get("steps", []))


def upstream(jobs: dict, name: str) -> set[str]:
    """Every job `name` transitively needs."""
    needs = jobs[name].get("needs", [])
    out = set([needs] if isinstance(needs, str) else needs)
    for n in list(out):
        out |= upstream(jobs, n)
    return out


def conformance_jobs(jobs: dict, live: bool) -> set[str]:
    return {
        n
        for n, j in jobs.items()
        if "pytest tests/conformance" in runs(j) and live == ("KC_CONFORMANCE_LIVE" in runs(j))
    }


def test_recorded_conformance_runs_on_every_pull_request():
    # 4.23 (E188) PR half: LiteLLM-bump PRs run the recorded suite, which holds the output-drop tests
    ci = load("ci.yml")
    assert "pull_request" in ci["on"]
    assert conformance_jobs(ci["jobs"], live=False), "ci.yml runs no recorded conformance job"


def test_output_drop_tests_gate_release_tags():
    # 4.23 (E188): on a release tag the output-drop tests (streaming and non-streaming) run before anything is
    # published, not only in a nightly job
    jobs = load("release.yml")["jobs"]
    gate = conformance_jobs(jobs, live=False) | conformance_jobs(jobs, live=True)
    assert gate, "release.yml runs no conformance job"
    for publish in ("images", "publish"):
        assert upstream(jobs, publish) & gate, f"release job {publish} does not need the conformance job"


def test_failed_conformance_blocks_release_artifacts_and_no_live_suite_in_a_release():
    # 4.30 (X121): release tag while the recorded suite failed -> image and publish jobs do not run. A release makes
    # no real model call: the live suite gates the LiteLLM-bump pull request (conformance-live.yml), not the release.
    jobs = load("release.yml")["jobs"]
    recorded = conformance_jobs(jobs, live=False)
    assert recorded and not conformance_jobs(jobs, live=True), "release.yml must run recorded conformance only"
    for publish in ("images", "publish"):
        assert upstream(jobs, publish) & recorded, f"release job {publish} does not need the conformance job"
    assert conformance_jobs(load("conformance-live.yml")["jobs"], live=True), "no live suite for LiteLLM bumps"


def test_live_suite_does_not_start_for_fork_pull_requests():
    # 4.31 (X122): LiteLLM-bump PR from a fork -> the live job does not start (no environment secrets)
    jobs = load("conformance-live.yml")["jobs"]
    for name in conformance_jobs(jobs, live=True):
        guard = str(jobs[name].get("if", ""))
        assert "head.repo" in guard and "github.repository" in guard, f"{name}: no fork guard ({guard!r})"


HERE = pathlib.Path(__file__).parent


def live_secret_names() -> set[str]:
    return {m for p in HERE.glob("test_*.py") for m in re.findall(r'live_secret\("([A-Z0-9_]+)"\)', p.read_text())}


def test_renovate_litellm_bump_triggers_the_live_suite():
    # 4.3: a Renovate LiteLLM bump edits the pinned digest in ops/litellm/Dockerfile (the manager's regex matches
    # the current line) and conformance-live runs on pull requests touching that file, with the flake policy
    renovate = json.loads((WORKFLOWS.parent / "renovate.json").read_text())
    (manager,) = [m for m in renovate["customManagers"] if "ops/litellm/Dockerfile" in str(m["managerFilePatterns"])]
    dockerfile = (WORKFLOWS.parents[1] / "ops" / "litellm" / "Dockerfile").read_text()
    assert any(re.search(p.replace("(?<", "(?P<"), dockerfile) for p in manager["matchStrings"])
    live = load("conformance-live.yml")
    assert "ops/litellm/Dockerfile" in live["on"]["pull_request"]["paths"]
    (job,) = conformance_jobs(live["jobs"], live=True)
    assert "--reruns 2" in runs(live["jobs"][job])
    assert live["jobs"][job].get("environment") == "conformance-live"


def test_live_job_gets_every_dedicated_account_secret():
    # 4.3: every dedicated live account the suite reads (`live_secret(<name>)`) is mapped from the
    # conformance-live environment's secrets into the live step
    live = load("conformance-live.yml")
    (job,) = conformance_jobs(live["jobs"], live=True)
    text = json.dumps(live["jobs"][job])
    names = live_secret_names()
    assert names, "no live_secret() use found"
    missing = sorted(n for n in names if f"secrets.{n}" not in text)
    assert not missing, f"conformance-live does not pass {missing}"


def test_faux_suite_fast_subset_on_every_pr_and_full_run_nightly():
    # 4.40: PR CI runs the plugin-level subset (`pytest server`), the matrix slice and N=8; the nightly runs the full
    # matrix and N=200, fake provider only (no secrets, no environment)
    ci = load("ci.yml")["jobs"]
    assert "uv run pytest server" in runs(ci["unit"])
    (conf,) = [s for s in ci["stack"]["steps"] if "pytest tests/conformance" in str(s.get("run", ""))]
    assert conf["env"]["KC_FAUX_N"] == "8" and "KC_FAUX_FULL" not in conf["env"]
    nightly = load("faux-nightly.yml")
    assert "schedule" in nightly["on"]
    (job,) = nightly["jobs"].values()
    (step,) = [s for s in job["steps"] if "test_faux_matrix.py" in str(s.get("run", ""))]
    assert step["env"]["KC_FAUX_FULL"] == "1" and int(step["env"]["KC_FAUX_N"]) >= 200
    text = (WORKFLOWS / "faux-nightly.yml").read_text()
    assert "secrets." not in text and "environment" not in job and "KC_CONFORMANCE_LIVE" not in text
