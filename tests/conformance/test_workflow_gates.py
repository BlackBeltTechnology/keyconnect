"""Conformance gates in the GitHub workflows (protocol-conformance "Conformance suite gates every release and LiteLLM
update", "Output-side drop tests gate releases", "Live suite accounts and flake policy"). No stack: the workflow
files are read and the job graph checked. `.github/**` is WP-release's; the failing gates are strict xfails until
the workflows carry them (see docs/build-log/WP-gateway-conformance.md "For WP-release")."""

import pathlib

import pytest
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


@pytest.mark.xfail(strict=True, reason="release.yml publishes without a conformance job (WP-release)")
def test_output_drop_tests_gate_release_tags():
    # 4.23 (E188): on a release tag the output-drop tests (streaming and non-streaming) run before anything is
    # published, not only in a nightly job
    jobs = load("release.yml")["jobs"]
    gate = conformance_jobs(jobs, live=False) | conformance_jobs(jobs, live=True)
    assert gate, "release.yml runs no conformance job"
    for publish in ("images", "publish"):
        assert upstream(jobs, publish) & gate, f"release job {publish} does not need the conformance job"


@pytest.mark.xfail(strict=True, reason="release.yml does not need the live suite before images/installers (WP-release)")
def test_failed_live_suite_blocks_release_artifacts():
    # 4.30 (X121): release tag while the live suite failed -> image and installer jobs do not run
    jobs = load("release.yml")["jobs"]
    live = conformance_jobs(jobs, live=True)
    assert live, "release.yml has no live conformance job"
    for publish in ("images", "publish"):
        assert upstream(jobs, publish) & live, f"release job {publish} does not need the live conformance job"


@pytest.mark.xfail(strict=True, reason="conformance-live has no fork guard (WP-release)")
def test_live_suite_does_not_start_for_fork_pull_requests():
    # 4.31 (X122): LiteLLM-bump PR from a fork -> the live job does not start (no environment secrets)
    jobs = load("conformance-live.yml")["jobs"]
    for name in conformance_jobs(jobs, live=True):
        guard = str(jobs[name].get("if", ""))
        assert "head.repo" in guard and "github.repository" in guard, f"{name}: no fork guard ({guard!r})"
