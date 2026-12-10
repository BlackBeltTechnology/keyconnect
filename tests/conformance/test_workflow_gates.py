"""Conformance gates in the GitHub workflows (protocol-conformance "Conformance suite gates every release",
"Output-side drop tests gate releases"). No stack: the workflow files are read and the job graph checked. Only two
workflows exist: ci.yml (fast tests, no stack) and release.yml (every stack test). `.github/**` is WP-release's."""

import json
import pathlib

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


def test_pull_request_ci_runs_the_plugin_level_subset_and_no_stack():
    # simplify-ci-workflows: PR / push CI runs the plugin-level faux subset (`pytest server`) and no stack suite;
    # the recorded conformance suite (output-drop tests, faux matrix slice, N=8) runs in the release
    ci = load("ci.yml")
    assert "pull_request" in ci["on"] and "schedule" not in ci["on"]
    assert "uv run pytest server" in runs(ci["jobs"]["unit"])
    assert not conformance_jobs(ci["jobs"], live=False) and "KC_STACK_UP" not in json.dumps(ci)


def test_release_runs_the_faux_slice_and_no_live_suite():
    # 4.40: the release runs the matrix slice and N=8, fake provider only; the full matrix is KC_FAUX_FULL=1 locally
    jobs = load("release.yml")["jobs"]
    (conf,) = [s for s in jobs["integration"]["steps"] if "pytest tests/conformance" in str(s.get("run", ""))]
    assert conf["env"]["KC_FAUX_N"] == "8" and "KC_FAUX_FULL" not in conf["env"]
    assert "KC_CONFORMANCE_LIVE" not in (WORKFLOWS / "release.yml").read_text()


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
    # no real model call (no workflow runs the live suite: it runs locally, KC_CONFORMANCE_LIVE=1).
    jobs = load("release.yml")["jobs"]
    recorded = conformance_jobs(jobs, live=False)
    assert recorded and not conformance_jobs(jobs, live=True), "release.yml must run recorded conformance only"
    for publish in ("images", "publish"):
        assert upstream(jobs, publish) & recorded, f"release job {publish} does not need the conformance job"
