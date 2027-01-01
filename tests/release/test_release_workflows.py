"""Static checks of the GitHub workflows: signing secrets only in the release workflow's protected environment
(13.36), no live-account secret in any workflow, release on tags only. Two workflows (simplify-ci-workflows): ci.yml
runs the fast tests on push / PR, release.yml every stack test and the install tests on every OS."""

import json
import os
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


TAG = "github.event_name == 'push'"  # release.yml: a version tag; workflow_dispatch is the dry run
SIGNING_ENV = {
    "release.yml": f"${{{{ {TAG} && 'release' || '' }}}}",
    "_desktop-build.yml": "${{ inputs.signing && 'release' || '' }}",
}


def test_signing_secrets_only_in_release_environment():
    """13.36: signing secrets are read only by jobs of the protected `release` environment: release.yml's jobs and
    the reusable desktop build, which enters `release` only when called with `signing: true` (by release.yml, the only
    caller)."""
    for f in WORKFLOWS.glob("*.yml"):
        wf = yaml.safe_load(f.read_text())
        for name, job in wf["jobs"].items():
            uses_signing = bool(SIGNING.search(yaml.safe_dump(job)))
            signs_images = "cosign sign" in yaml.safe_dump(job)
            if uses_signing or signs_images:
                assert f.name in SIGNING_ENV, (f.name, name)
                assert job.get("environment") == SIGNING_ENV[f.name], (f.name, name)
            if job.get("uses") == "./.github/workflows/_desktop-build.yml":
                signing = job["with"]["signing"]
                assert signing == (f"${{{{ {TAG} }}}}" if f.name == "release.yml" else False), (f.name, name)
                assert ("secrets" in job) is (f.name == "release.yml"), (f.name, name)


def test_release_runs_only_on_version_tags():
    on = triggers(load("release.yml"))
    assert set(on) == {"push", "workflow_dispatch"} and set(on["push"]) == {"tags"}


def test_release_dry_run_publishes_and_signs_nothing():
    """release-deployment "Release dry run": workflow_dispatch runs every job up to the offline smoke and a publish
    preview with the manifests' version, outside the `release` environment (no secrets, no updater .sig), pushes
    no image (OCI archives as artifacts, a runner-local registry for the offline sets), signs nothing, creates no
    tag or release. dry_run=false is refused: only a tag publishes."""
    wf = load("release.yml")
    inputs = triggers(wf)["workflow_dispatch"]["inputs"]
    assert inputs["dry_run"]["default"] is True and inputs["dry_run"]["type"] == "boolean"
    stamp = json.dumps(wf["jobs"]["stamp"])
    assert "tauri.conf.json" in stamp and "only a version tag publishes" in stamp
    publishing = ("cosign sign", "gh release create", "push: true", "git push", "git tag", "git commit")
    for name, job in wf["jobs"].items():
        if "environment" in job:
            assert TAG in job["environment"], name
        for step in job.get("steps", []):
            text = json.dumps(step)
            if step.get("if") == TAG.replace("==", "!="):  # dry-run step: may only echo the release command
                assert not any(p in text for p in publishing[::2]) and "\ngh release" not in step.get("run", "")
            elif any(p in text for p in publishing):
                assert step.get("if", "").startswith(TAG), (name, step.get("name"))  # stamp: + guard
    assert "--no-updater-sig" in (ROOT / ".github/scripts/release-sums.sh").read_text()
    for name in ("images", "installers"):
        assert "type=oci" in json.dumps(wf["jobs"][name]), name


def test_tag_is_the_whole_release_stamp_first():
    """release-deployment "Tag-driven release": the first job stamps the tag's version (set-version.py + CHANGELOG),
    refuses a commit outside develop (releases are tagged from develop only), commits as github-actions[bot] with
    [skip ci], moves the tag; only it (and `branches`, after publish) may write; every job builds its `sha`, never
    github.ref; the stamp's own tag push is skipped; a dry run stamps each job's workspace only. master/develop
    move only after a successful publish (job `branches`): a failed build leaves both untouched."""
    wf = load("release.yml")
    jobs = wf["jobs"]
    assert next(iter(jobs)) == "stamp" and jobs["prepare"]["needs"] == "stamp"
    assert wf["permissions"] == {"contents": "read"} and jobs["stamp"]["permissions"] == {"contents": "write"}
    for name, job in jobs.items():
        if name != "publish":  # publish: contents write for `gh release create` only
            writer = name in ("stamp", "branches")
            assert job.get("permissions", {}).get("contents", "read") in ("read", "write" if writer else "")
    assert wf["concurrency"] == {"group": "release-${{ github.ref }}", "cancel-in-progress": False}
    steps = {s.get("id"): s for s in jobs["stamp"]["steps"] if s.get("id")}
    run = steps["stamp"]["run"]
    assert steps["stamp"]["if"] == f"{TAG} && steps.guard.outputs.skip != 'true'"
    for piece in (
        'git merge-base --is-ancestor "$b" origin/develop',
        "is not on develop: refused",
        'set-version.py "$VERSION" --changelog',
        '--check "$VERSION"',
        'git commit -q -m "release $VERSION: version stamp [skip ci]"',
        'git tag -f "$TAG" "$s"',
        'push -f origin "refs/tags/$TAG"',
        "git diff --cached --quiet",
        "GIT_COMMITTER_DATE",
    ):
        assert piece in run, piece
    assert ':refs/heads/master"' not in run  # branches move after publish
    assert 'is-ancestor "$b" origin/master' not in run  # a tag on a master-only commit is refused
    assert "push origin " not in run.replace("push -f origin ", "")
    assert run.index("git commit") < run.index("git tag -f")
    assert "github-actions[bot]" in run
    # a re-run finds the tag on its stamp commit (not yet on a branch): the check uses the stamp's parent
    assert 'b=$t; [ "$(git log -1 --format=%s "$t")" = "release $VERSION: version stamp [skip ci]" ] && b=$t^' in run
    branches = jobs["branches"]
    assert list(jobs)[-1] == "branches" and branches["needs"] == ["prepare", "publish", "npm"]
    # both branches are protected: only the deploy key in the tag-only `release` environment may push to them
    assert branches["permissions"] == {"contents": "read"}
    assert branches["environment"] == f"${{{{ {TAG} && 'release' || '' }}}}"
    checkout = next(s for s in branches["steps"] if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["ssh-key"] == "${{ secrets.RELEASE_DEPLOY_KEY }}" and "token" not in checkout["with"]
    move = next(s for s in branches["steps"] if s.get("id") == "branches")
    assert move["if"] == TAG
    for piece in (
        'push origin "$s:refs/heads/master"',
        'merge -q --no-ff -m "release $VERSION: merge master into develop [skip ci]"',
        "github-actions[bot]",
    ):
        assert piece in move["run"], piece
    assert move["run"].index("refs/heads/master") < move["run"].index("push origin develop")
    guard = steps["guard"]["run"]
    assert "version stamp [skip ci]" in guard and "BEFORE" in guard and "skip=true" in guard
    assert jobs["prepare"]["if"] == "needs.stamp.outputs.skip != 'true'"
    dry = steps["dry"]
    assert dry["if"] == TAG.replace("==", "!=") and "set-version.py" in dry["run"] and "git " in dry["run"]
    assert not any(p in dry["run"] for p in ("git push", "git commit", "git tag"))
    assert wf["env"]["SET_VERSION"] == f"${{{{ {TAG} && '--check' || '--write' }}}}"
    later = json.dumps({k: v for k, v in jobs.items() if k != "stamp"})
    assert "github.ref" not in later.replace("github.ref_name", "")
    for name, job in jobs.items():
        if name == "stamp":
            continue
        if "uses" in job:
            assert job["with"]["ref"] == "${{ needs.prepare.outputs.sha }}" and job["with"]["set_version"] is True
            continue
        for i, step in enumerate(job["steps"]):
            if step.get("uses", "").startswith("actions/checkout@"):
                sha = "needs.stamp.outputs.sha" if name == "prepare" else "needs.prepare.outputs.sha"
                assert step["with"]["ref"] == f"${{{{ {sha} }}}}", name
                stamp = job["steps"][i + 1]
                assert stamp["run"] == 'python3 .github/scripts/set-version.py "$SET_VERSION" "$STAMP_VERSION"', name
    desktop = desktop_build()["build"]["steps"]
    names = [s.get("name", "") for s in desktop]
    i = names.index("Version stamp (a tag build is already stamped; dry run - this workspace only)")
    assert desktop[i]["if"] == "inputs.set_version" and i < next(
        n for n, s in enumerate(desktop) if s.get("run", "").startswith("npm ci --prefix client ")
    )


def test_pull_request_workflows_have_no_signing_or_id_token():
    text = (WORKFLOWS / "ci.yml").read_text()
    assert not SIGNING.search(text) and "id-token" not in text and "secrets." not in text
    assert "pull_request_target" not in text  # fork PRs never get repository secrets


def test_release_runs_recorded_conformance_before_publishing_and_no_live_suite():
    """4.23/4.30 (E188, X121): on a release tag the recorded suite (output-drop tests included, fake provider) runs
    before any image or installer is published; a failed suite blocks `images` and `publish`. A release makes no
    real model call: the live suite runs only locally (KC_CONFORMANCE_LIVE=1), in no workflow."""
    jobs = load("release.yml")["jobs"]
    recorded = jobs["integration"]
    assert "pytest tests/conformance" in yaml.safe_dump(recorded)
    assert "KC_CONFORMANCE_LIVE" not in yaml.safe_dump(recorded) and "secrets." not in yaml.safe_dump(recorded)
    text = (WORKFLOWS / "release.yml").read_text()
    assert "conformance-live" not in jobs and "KC_CONFORMANCE_LIVE" not in text and "KC_LIVE_" not in text
    for publish in ("images", "publish"):
        assert "integration" in jobs[publish]["needs"], publish
    # images-warm (cache fill, parallel to the desktop legs) pushes and signs nothing
    warm = yaml.safe_dump(jobs["images-warm"])
    assert "type=cacheonly" in warm and "push: true" not in warm and "cosign" not in warm


def test_no_workflow_reads_a_live_account_secret():
    """4.31/13.43 (X122, X435): no workflow runs the live suite, so no live account secret is read anywhere."""
    for f in WORKFLOWS.glob("*.yml"):
        text = f.read_text()
        assert "KC_LIVE_" not in text and "KC_CONFORMANCE_LIVE" not in text and "conformance:live" not in text, f.name


def test_nothing_published_before_the_set_check_and_audit():
    jobs = load("release.yml")["jobs"]
    assert {"audit", "sign-set"} <= set(jobs["images"]["needs"])
    assert "release-sums.sh" in yaml.safe_dump(jobs["sign-set"])
    assert "push" not in yaml.safe_dump(jobs["sign-set"]).replace("--pinentry", "").replace(TAG, "")
    assert {"images", "sign-set"} <= set(jobs["publish"]["needs"])
    steps = [s.get("name", "") for s in jobs["images"]["steps"]]
    assert steps.index("LiteLLM files unchanged by the plugin") < steps.index("Build and push amd64 + arm64")


def desktop_build() -> dict:
    return load("_desktop-build.yml")["jobs"]


def test_desktop_verification_split():
    """12.39: every OS build reports build, signing, scan, startup smoke and its package checks; publishing waits on
    the per-OS checklist approval (protected environment `desktop-checklist`)."""
    jobs = load("release.yml")["jobs"]
    assert jobs["desktop"]["uses"] == "./.github/workflows/_desktop-build.yml"
    assert jobs["desktop"]["with"]["legs"] == "all"
    build = desktop_build()["build"]
    steps = {s.get("id"): s for s in build["steps"] if s.get("id")}
    assert "client/scripts/scan-binary.sh" in steps["scan"]["run"]
    assert "client/scripts/startup-smoke.sh" in steps["smoke"]["run"]
    assert steps["smoke"]["if"] == "always() && steps.build.outcome == 'success'"  # also after a failed scan
    assert "macos-dmg-checks.sh" in steps["macos"]["run"] and "linux-package-smoke.sh" in steps["linux"]["run"]
    assert "windows-nsis-smoke.ps1" in steps["nsis"]["run"] and "-Previous" in steps["upgrade"]["run"]
    report = build["steps"][-1]
    assert report["if"] == "always()" and "GITHUB_STEP_SUMMARY" in report["run"]
    for step in ("build", "scan", "smoke", "nsis", "upgrade"):
        assert f"steps.{step}.outcome" in yaml.safe_dump(report)
    gate = jobs["desktop-checklist"]
    assert gate["environment"] == f"${{{{ {TAG} && 'desktop-checklist' || '' }}}}" and "desktop" in gate["needs"]
    assert "desktop-checklist" in jobs["publish"]["needs"] and "desktop-checklist" in jobs["images"]["needs"]
    assert "RELEASE-CHECKLIST.md" in yaml.safe_dump(gate)


def test_desktop_build_has_six_native_legs_and_a_legs_filter():
    """release-deployment "Installers per platform": macOS arm64 + x64, Linux x64 + arm64, Windows x64 + arm64,
    each on a native runner; the `legs` input filters before fan-out; the build never publishes."""
    run = desktop_build()["resolve"]["steps"][0]["run"]
    legs = re.findall(r'"platform":"(\w+)","arch":"(\w+)"', run)
    assert sorted(legs) == sorted(
        [
            ("darwin", "arm64"),
            ("darwin", "x64"),
            ("linux", "x64"),
            ("linux", "arm64"),
            ("win32", "x64"),
            ("win32", "arm64"),
        ]
    )
    text = (WORKFLOWS / "_desktop-build.yml").read_text()
    assert "gh release create" not in text and "push: true" not in text and "packages: write" not in text
    assert "--bundles" in text and "msi" not in text and "rpm" not in text


def test_ci_branch_is_develop_and_no_workflow_names_main():
    """`develop` is the work (default) branch releases are tagged from; `master` only follows published releases
    (moved by the release workflow, `[skip ci]`), so no CI on it; there is no `main` branch. CI can be dispatched
    on any branch (pre-merge runs of a feature branch)."""
    on = triggers(load("ci.yml"))
    assert on["push"]["branches"] == ["develop"] and "workflow_dispatch" in on
    for f in WORKFLOWS.glob("*.yml"):
        assert not re.search(r"\bmain\b(?!-stable)", f.read_text()), f.name


def test_previous_release_api_runs_on_the_new_schema():
    """13.18 (E498): the release `integration` job (part `checks`) starts the previous release's keyconnect-api on
    the schema this build migrated and reruns the smoke suite (the script itself is L2 `test_release_compat.py`);
    tags are fetched, ghcr is readable, and no earlier tag means an explicit skip notice, not a silent pass."""
    job = load("release.yml")["jobs"]["integration"]
    assert job["permissions"] == {"contents": "read", "packages": "read"}
    checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0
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
    """Security review 14.2 L9: an empty updater public key fails the build instead of shipping apps that can never
    self-update; the key is committed in tauri.conf.json (its private half only in the `release` environment)."""
    build = next(s for s in desktop_build()["build"]["steps"] if "tauri build" in s.get("run", ""))
    run = build["run"]
    check = run.index('test -n "$pubkey"')
    assert check < run.index("tauri build")
    conf = json.loads((ROOT / "client/src-tauri/tauri.conf.json").read_text())
    assert conf["plugins"]["updater"]["pubkey"].strip()


APPLE_SECRETS = (
    "APPLE_CERTIFICATE",
    "APPLE_CERTIFICATE_PASSWORD",
    "APPLE_SIGNING_IDENTITY",
    "APPLE_ID",
    "APPLE_PASSWORD",
    "APPLE_TEAM_ID",
)


def test_release_refuses_a_mac_build_without_every_apple_secret(tmp_path):
    """release-deployment "Apple signing secrets are mandatory": with `signing`, a macOS leg stops before the build and
    names each missing secret. A dry run (signing: false), Windows and Linux never stop. The step sees no value."""
    steps = desktop_build()["build"]["steps"]
    names = [s.get("name") for s in steps]
    step = steps[names.index("Signing material present")]
    assert names.index("Signing material present") < names.index("Build (sign and notarize when the secrets exist)")
    assert step["env"]["SIGNING"] == "${{ inputs.signing }}"
    for name, value in step["env"].items():
        if "secrets." in value:
            assert re.fullmatch(r"\$\{\{ secrets\.\w+ != '' \}\}", value), name

    def run(missing: tuple[str, ...] = (), signing: str = "true", platform: str = "darwin") -> tuple[int, str, str]:
        env = {"PATH": os.environ["PATH"], "PLATFORM": platform, "SIGNING": signing}
        for name, value in step["env"].items():
            secret = re.search(r"secrets\.(\w+)", value)
            if secret:
                env[name] = str(secret.group(1) not in missing).lower()
        out = tmp_path / "out"
        out.write_text("")
        env["GITHUB_OUTPUT"] = str(out)
        cmd = ["bash", "-eo", "pipefail", "-c", step["run"]]
        done = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
        return done.returncode, done.stdout, out.read_text()

    code, _, out = run()
    assert code == 0 and "os_signed=true" in out and "notarized=true" in out
    for secret in APPLE_SECRETS:
        code, log, _ = run((secret,))
        error = next(line for line in log.splitlines() if line.startswith("::error::"))
        assert code == 1 and [n for n in APPLE_SECRETS if n in re.findall(r"\w+", error)] == [secret], error
    code, log, _ = run(APPLE_SECRETS)
    assert code == 1 and all(n in log for n in APPLE_SECRETS)
    code, _, out = run(APPLE_SECRETS, signing="false")
    assert code == 0 and "os_signed=false" in out and "notarized=false" in out
    for platform in ("win32", "linux"):
        assert run(APPLE_SECRETS, platform=platform)[0] == 0


def test_release_builds_the_server_artifacts_before_publishing():
    """release-deployment "Server release artifacts": bundle pinned to the pushed digests (after images), in the
    installers image, offline image sets for amd64 + arm64 under the 2 GiB asset limit, an offline deploy.sh smoke
    of single-host on a runner, every deployment example (10.2); publish waits for all of them and checks the full
    set (--server all)."""
    jobs = load("release.yml")["jobs"]

    def runs(job: dict) -> str:
        return "\n".join(step.get("run", "") for step in job["steps"])

    bundle = runs(jobs["server-bundle"])
    assert {"images", "sign-set"} <= set(jobs["server-bundle"]["needs"])
    assert "server_bundle.py bundle" in bundle and "server_bundle.py check" in bundle and "tar -tzf" in bundle
    assert "imagetools inspect" in bundle
    installers = runs(jobs["installers"])  # desktop set + bundle meet here: one SHA256SUMS and the set check
    assert {"server-bundle", "sign-set"} <= set(jobs["installers"]["needs"])
    assert 'release-sums.sh dist "$VERSION" bundle' in installers and "context: dist" in yaml.safe_dump(
        jobs["installers"]
    )
    assert installers.index("release-sums.sh") < installers.index("cosign sign")
    images = jobs["server-images"]
    assert images["strategy"]["matrix"]["arch"] == ["amd64", "arm64"] and "installers" in images["needs"]
    assert "docker save" in runs(images) and "2147483648" in runs(images)
    # the offline smoke runs on the amd64 server-images leg after emptying Docker (no separate job, no re-download)
    smoke = runs(images)
    assert "docker system prune -af --volumes" in smoke
    assert smoke.index("docker system prune") < smoke.index("./deploy.sh up")
    for step in ("sha256sum", "KEYCONNECT_OFFLINE_IMAGES", "./deploy.sh check", "./deploy.sh up", "/api/public/config",
                 "./deploy.sh down"):  # fmt: skip
        assert step in smoke, step
    assert "install.sh" not in smoke
    assert {"installers", "server-images", "examples"} <= set(
        jobs["publish"]["needs"]
    ) and "server-" + "smoke" not in jobs
    assert 'release-sums.sh dist "$VERSION" all' in runs(jobs["publish"])


def test_stable_release_is_pinned_latest_prerelease_never():
    """release-deployment "Tag-driven release": a stable version is published explicitly as the repository's Latest
    release; a `-` pre-release is a prerelease and never becomes Latest. The dry-run preview shows the same flags."""
    publish = load("release.yml")["jobs"]["publish"]["steps"]
    for name in ("GitHub release", "Dry run - the release that would be created (no tag, no release)"):
        run = next(s for s in publish if s.get("name") == name)["run"]
        assert "flags=(--latest); case $VERSION in *-*) flags=(--prerelease --latest=false) ;; esac" in run, name


def test_examples_matrix_covers_every_leg_and_gates_the_release():
    """modular-server-deployment 10.2: the reusable examples workflow runs one leg per test in
    tests/examples/test_deploy_examples.py, and the release cannot publish without it (push CI does not run it)."""
    import re

    legs = load("_examples.yml")["jobs"]["leg"]["strategy"]["matrix"]["example"]
    tests = re.findall(r"^def (test_\w+)\(", (ROOT / "tests/examples/test_deploy_examples.py").read_text(), re.M)
    assert sorted("test_" + leg.replace("-", "_") for leg in legs) == sorted(tests)
    assert "examples" not in load("ci.yml")["jobs"]
    rel = load("release.yml")["jobs"]
    assert rel["examples"]["uses"] == "./.github/workflows/_examples.yml" and "examples" in rel["publish"]["needs"]


def test_npm_job_trusted_publishing_after_publish():
    """add-pi-provider-package D5: `npm` publishes @blackbelt-technology/pi-keyconnect after `publish`, before
    `branches`, only in the `release` environment with OIDC (id-token: write), no token, no --provenance (private
    repo), `--tag next` for a pre-release; a dry run only `npm publish --dry-run`."""
    wf = load("release.yml")
    jobs, npm = wf["jobs"], wf["jobs"]["npm"]
    assert "npm" in jobs["branches"]["needs"] and "publish" in npm["needs"]
    assert npm["environment"] == SIGNING_ENV["release.yml"]
    assert npm["permissions"] == {"id-token": "write", "contents": "read"}
    assert [n for n, j in jobs.items() if "id-token" in j.get("permissions", {}) and "npm" in n] == ["npm"]
    text = (WORKFLOWS / "release.yml").read_text()
    assert "--provenance" not in text and "NPM_TOKEN" not in text and "NODE_AUTH_TOKEN" not in text
    dump = json.dumps(npm)
    for piece in (
        "npm view",
        "npm publish --dry-run",
        "npm publish --access public",
        "tag=next",
        "tag=latest",
        '--tag \\"$tag',
        "https://registry.npmjs.org",
    ):
        assert piece in dump, piece
    assert "client/pi-provider-tests/package-lock.json" in json.dumps(wf["jobs"]["audit"])


def run_steps(job: dict) -> str:
    return "\n".join(s.get("run", "") for s in job["steps"])


def test_pi_provider_package_conformance_leg_in_the_release():
    """add-pi-provider-package 6.1 (D7): the package's stack leg runs after the pytest conformance in the release
    `integration` job (npm ci first, KC_STACK_UP=1, no live/secrets); its live Claude leg runs only locally."""
    leg = "npm run conformance --prefix client/pi-provider-tests"
    run = run_steps(load("release.yml")["jobs"]["integration"])
    assert "npm ci --prefix client/pi-provider-tests" in run
    assert "KC_STACK_UP=1 " + leg in run
    assert run.index("pytest tests/conformance") < run.index(leg)


def test_only_ci_and_release_workflows():
    """simplify-ci-workflows: ci.yml (push / PR) and release.yml (tag, dry run) plus the two reusable workflows the
    release calls; no nightly, live, desktop-only, drill or deploy workflow."""
    names = sorted(p.name for p in WORKFLOWS.glob("*.y*ml"))
    assert names == ["_desktop-build.yml", "_examples.yml", "ci.yml", "codeql.yml", "release.yml"]
    for f in ("_desktop-build.yml", "_examples.yml"):
        assert set(triggers(load(f))) == {"workflow_call"}, f


def test_ci_is_fast_tests_only_and_the_release_runs_every_stack_test():
    """Push and PR run lint, types, L1, the pi package, release scripts, the secret scan and the no-stack L3 suites
    (admin mock, built plugin against a fake API): no stack, no schedule.
    The release `integration` job runs every L2 shard, the overlays and `checks` (image scans, recorded
    conformance, previous api, L3) on the tagged code; images and publish need it; examples gate publish."""
    ci = load("ci.yml")
    assert set(triggers(ci)) == {"pull_request", "push", "workflow_dispatch"}
    assert set(ci["jobs"]) == {
        "lint",
        "types",
        "unit",
        "pi-provider",
        "release",
        "secrets",
        "admin-mock",
        "plugin-built",
    }
    assert "KC_STACK_UP" not in (WORKFLOWS / "ci.yml").read_text()
    unit = " ".join(s.get("run", "") for s in ci["jobs"]["unit"]["steps"])
    assert "cargo build --release" not in unit and "scan-binary" not in unit
    jobs = load("release.yml")["jobs"]
    job = jobs["integration"]
    assert job["needs"] == "prepare" and job["strategy"]["fail-fast"] is False
    assert job["strategy"]["matrix"]["part"] == ["l2-0", "l2-1", "l2-2", "l2-3", "l2-overlays", "checks"]
    checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["ref"] == "${{ needs.prepare.outputs.sha }}"
    run = run_steps(job)
    for piece in ("KC_STACK_UP=1 uv run pytest", "image_secret_scan.py", "test_release_supply_chain.py",
                  "pytest tests/conformance", "previous-api-compat.sh", "npx playwright test ||",
                  "playwright test -c stack-state.config.ts"):  # fmt: skip
        assert piece in run, piece
    for need in ("images", "publish"):
        assert "integration" in jobs[need]["needs"], need
    assert "examples" in jobs["publish"]["needs"]


def test_codeql_runs_security_and_quality_for_python_and_javascript():
    """group-admins-and-admin-plugin 8.5 (web-security "CodeQL runs in CI"): CodeQL with the security-and-quality
    suites for Python and JavaScript/TypeScript on every pull request and on the work branch, results uploaded
    (security-events: write) so a new high or critical alert blocks the pull request through code scanning merge
    protection; vendored and built files are not scanned."""
    wf = load("codeql.yml")
    on = triggers(wf)
    assert "pull_request" in on and "develop" in on["push"]["branches"]
    assert wf["permissions"] == {"contents": "read"}
    job = wf["jobs"]["analyze"]
    assert job["permissions"] == {"contents": "read", "security-events": "write"}
    assert sorted(job["strategy"]["matrix"]["language"]) == ["javascript-typescript", "python"]
    init = next(s for s in job["steps"] if s.get("uses", "").startswith("github/codeql-action/init@"))
    assert init["with"]["queries"] == "security-and-quality" and init["with"]["languages"] == "${{ matrix.language }}"
    ignored = yaml.safe_load(init["with"]["config"])["paths-ignore"]
    assert {"**/node_modules/**", "**/dist/**"} <= set(ignored)
    assert any(s.get("uses", "").startswith("github/codeql-action/analyze@") for s in job["steps"])
