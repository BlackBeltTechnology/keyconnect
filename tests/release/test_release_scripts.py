"""CI release scripts: rollback notes (13.45), dependency audit gate (13.37), release file set check (13.32, 13.33)."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / ".github/scripts"


def py(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True, text=True, check=False)


# ---- rollback notes (13.45)


def _migrations(root: Path, **sql: str) -> Path:
    for name, body in sql.items():
        (root / name).mkdir(parents=True)
        (root / name / "migration.sql").write_text(body)
    return root


def notes(tmp_path: Path, new_sql: dict[str, str], pg=("16", "16"), kc=("26.0.5", "26.0.5"), previous="9.0.0") -> str:
    base = {"20250101_init": 'CREATE TABLE "A" ("id" TEXT);\nALTER TABLE "A" DROP COLUMN "old";\n'}
    old = _migrations(tmp_path / "old", **base)
    new = _migrations(tmp_path / "new", **base, **new_sql)
    r = py(
        "rollback_notes.py",
        *("--old-migrations", str(old), "--new-migrations", str(new)),
        *("--old-postgres", pg[0], "--new-postgres", pg[1]),
        *("--old-keycloak", kc[0], "--new-keycloak", kc[1], "--previous", previous),
    )
    assert r.returncode == 0, r.stderr
    return r.stdout


RESTORE = "restore the pre-upgrade backup"


def test_added_column_allows_version_revert(tmp_path):
    out = notes(tmp_path, {"20250201_add": 'ALTER TABLE "A" ADD COLUMN "b" TEXT; -- DROP COLUMN in a comment\n'})
    assert RESTORE not in out and "deploy.sh upgrade" in out  # the old DROP in an existing migration does not count


def test_dropped_column_means_restore(tmp_path):
    out = notes(tmp_path, {"20250201_drop": 'ALTER TABLE "A" DROP COLUMN "b";\n'})
    assert RESTORE in out and "changed LiteLLM's database" in out
    assert "20250201_drop" not in out and "DROP" not in out and len(out.splitlines()) == 2  # SQL: build log only


def test_postgres_major_means_restore(tmp_path):
    assert RESTORE in notes(tmp_path, {}, pg=("16", "17"))


def test_keycloak_minor_allows_version_revert(tmp_path):
    assert RESTORE not in notes(tmp_path, {}, kc=("26.0.5", "26.1.0"))
    assert RESTORE in notes(tmp_path / "x", {}, kc=("25.0.6", "26.0.0"))


# ---- the changelog in the release text


CHANGES = """# Changelog

## Unreleased

- next: thing

## 1.2.0 (2026-01-02)

### Breaking changes
- One provider is
  no longer offered.

### Fixed
- A bug.

## 1.1.0 (2026-01-01)

- old
"""


def _section(tmp_path: Path, version: str, text: str = CHANGES) -> str:
    (tmp_path / "CHANGELOG.md").write_text(text)
    r = py("changelog_section.py", version, "--file", str(tmp_path / "CHANGELOG.md"))
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_release_text_is_the_changelog_section_of_the_version(tmp_path):
    """Lines are joined: GitHub shows a line break inside a list entry of a release as a break."""
    want = "### Breaking changes\n- One provider is no longer offered.\n\n### Fixed\n- A bug.\n"
    assert _section(tmp_path, "1.2.0") == want
    assert _section(tmp_path, "1.1.0") == "- old\n"


def test_release_text_of_a_version_not_stamped_yet_is_the_unreleased_section(tmp_path):
    assert _section(tmp_path, "1.3.0-rc.1") == "- next: thing\n"
    assert _section(tmp_path, "9.9.9", "# Changelog\n") == "No changes listed.\n"


def test_release_notes_start_with_the_changelog():
    sh = (SCRIPTS / "release-notes.sh").read_text()
    assert sh.index('echo "## KeyConnect') < sh.index("/changelog_section.py") < sh.index("/rollback_notes.py")


# ---- audit gate (13.37)


def _report(tmp_path: Path, severity: str, ecosystem: str) -> str:
    report = {
        "results": [
            {
                "packages": [
                    {
                        "package": {"name": "fixture", "version": "1.0.0", "ecosystem": ecosystem},
                        "groups": [{"ids": ["GHSA-test"], "max_severity": severity}],
                    }
                ]
            }
        ]
    }
    f = tmp_path / f"osv-{ecosystem}-{severity}.json"
    f.write_text(json.dumps(report))
    return str(f)


def test_audit_moderate_passes_high_and_critical_fail(tmp_path):
    for eco in ("PyPI", "crates.io", "npm"):
        assert py("audit_gate.py", _report(tmp_path, "5.3", eco)).returncode == 0
        for sev in ("7.5", "9.8", "critical"):
            r = py("audit_gate.py", _report(tmp_path, sev, eco))
            assert r.returncode == 1 and "GHSA-test" in r.stdout and eco in r.stdout
    assert py("audit_gate.py", _report(tmp_path, "", "npm")).returncode == 0


# ---- minimum rollback version (.github/rollback-floor)

FLOOR = ROOT / ".github/rollback-floor"


def floor() -> str:
    lines = [ln.split("#")[0].strip() for ln in FLOOR.read_text().splitlines()]
    return next(ln for ln in lines if ln)


def test_floor_is_this_or_the_next_minor():
    """A floor far ahead would switch the previous-release check off for good."""
    found = re.search(r'^version = "(\d+)\.(\d+)', (ROOT / "pyproject.toml").read_text(), re.M)
    now = (int(found[1]), int(found[2]))
    assert tuple(int(x) for x in floor().split(".")[:2]) <= (now[0], now[1] + 1)


def test_previous_release_below_the_floor_means_restore(tmp_path):
    out = notes(tmp_path, {}, previous="0.1.0")
    assert RESTORE in out and "0.1.0" in out and floor() in out
    assert RESTORE not in notes(tmp_path / "x", {}, previous=floor())


def _compat(script: Path, version: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(script), "img", version], capture_output=True, text=True, check=False)


def test_previous_api_check_is_skipped_only_below_a_declared_floor(tmp_path):
    script = SCRIPTS / "previous-api-compat.sh"
    r = _compat(script, "0.1.0")
    assert r.returncode == 0 and "::notice::" in r.stdout and "restore the backup" in r.stdout
    # no declaration (or a broken one): the job fails, it never skips silently
    copy = tmp_path / ".github/scripts" / script.name
    copy.parent.mkdir(parents=True)
    copy.write_text(script.read_text())
    for body in (None, "", "# nothing\n", "next\n"):
        if body is not None:
            (tmp_path / ".github/rollback-floor").write_text(body)
        r = _compat(copy, "0.1.0")
        assert r.returncode != 0 and "rollback-floor" in r.stderr, body


# ---- release set (13.32, 13.33)


def _release(d: Path, v: str, gpg: bool = True, sig: bool = True) -> None:
    """The release names (release-deployment "Installers per platform"): 10 installers, 6 update files."""
    d.mkdir()
    debs = [f"keyconnect_{v}_{a}.deb" for a in ("amd64", "arm64")]
    # without the updater key Tauri builds no macOS update archive (createUpdaterArtifacts needs the key)
    kinds = ("app.tar.gz", "AppImage") if sig else ("AppImage",)
    updates = [f"KeyConnect-{v}-{a}.{f}" for a in ("x64", "arm64") for f in kinds]
    updates += [f"KeyConnect-Setup-{v}-{a}.exe" for a in ("x64", "arm64")]
    files = updates + debs + [f"KeyConnect-{v}-{a}.dmg" for a in ("x64", "arm64")]
    files += [f"KeyConnect-{v}-{a}-portable.zip" for a in ("x64", "arm64")]
    for n in files:
        (d / n).write_bytes(n.encode())
    for n in (updates + debs) if sig else []:
        (d / f"{n}.sig").write_text("sig")
    (d / "SHA256SUMS").write_text("".join(f"{hashlib.sha256(n.encode()).hexdigest()}  {n}\n" for n in files))
    if gpg:
        for n in debs + [f"KeyConnect-{v}-{a}.AppImage" for a in ("x64", "arm64")]:
            (d / f"{n}.asc").write_text("asc")
        (d / "keyconnect-gpg.asc").write_text("key")
        (d / "gpg-fingerprint.txt").write_text("ABCD")


def test_release_set_complete(tmp_path):
    _release(tmp_path / "r", "0.9.0")
    assert py("check_release_set.py", str(tmp_path / "r"), "0.9.0").returncode == 0


def test_release_set_without_gpg_needs_the_flag(tmp_path):
    """No GPG key configured: the set is complete only with `--no-gpg` (Linux packages unsigned)."""
    _release(tmp_path / "r", "0.9.0", gpg=False)
    r = py("check_release_set.py", str(tmp_path / "r"), "0.9.0")
    assert r.returncode == 1 and "missing: keyconnect_0.9.0_amd64.deb.asc" in r.stdout
    assert py("check_release_set.py", str(tmp_path / "r"), "0.9.0", "--no-gpg").returncode == 0


def test_release_set_needs_the_tauri_signature_of_each_deb(tmp_path):
    """A tag run with the updater key: Tauri also signs the .deb bundles (v0.1.1); a missing one is refused."""
    _release(tmp_path / "r", "0.9.0")
    (tmp_path / "r" / "keyconnect_0.9.0_arm64.deb.sig").unlink()
    r = py("check_release_set.py", str(tmp_path / "r"), "0.9.0")
    assert r.returncode == 1 and "missing: keyconnect_0.9.0_arm64.deb.sig" in r.stdout


def test_release_set_without_updater_signatures_only_with_the_dry_run_flag(tmp_path):
    """Dry run (workflow_dispatch, no `release` environment): no Tauri `.sig` files; the set passes only with
    `--no-updater-sig`, which also rejects a stray `.sig`. Without the key Tauri builds no macOS `.app.tar.gz`, so the
    dry run does not expect them (run 45151825818)."""
    _release(tmp_path / "r", "0.9.0", sig=False)
    r = py("check_release_set.py", str(tmp_path / "r"), "0.9.0")
    assert r.returncode == 1 and "missing: KeyConnect-0.9.0-x64.AppImage.sig" in r.stdout
    r = py("check_release_set.py", str(tmp_path / "r"), "0.9.0", "--no-updater-sig")
    assert r.returncode == 0 and "no updater signatures" in r.stdout, r.stdout


def test_release_set_names_are_product_prefixed_versioned_and_arch_tagged(tmp_path):
    """Never a bare Setup.exe or an msi/rpm: a leftover Tauri name is unexpected and the release name missing."""
    d = tmp_path / "r"
    _release(d, "0.9.0")
    (d / "KeyConnect-Setup-0.9.0-x64.exe").rename(d / "Setup.exe")
    (d / "KeyConnect_0.9.0_x64_en-US.msi").write_bytes(b"msi")
    r = py("check_release_set.py", str(d), "0.9.0")
    assert "missing: KeyConnect-Setup-0.9.0-x64.exe" in r.stdout
    assert "unexpected: Setup.exe" in r.stdout and "unexpected: KeyConnect_0.9.0_x64_en-US.msi" in r.stdout


def test_release_set_with_other_app_version_fails(tmp_path):
    _release(tmp_path / "r", "0.8.9")
    r = py("check_release_set.py", str(tmp_path / "r"), "0.9.0")
    assert r.returncode == 1 and "missing: KeyConnect-0.9.0-arm64.dmg" in r.stdout


def test_release_set_manifest_or_flipped_byte_fails(tmp_path):
    d = tmp_path / "r"
    _release(d, "0.9.0")
    (d / "latest.json").write_text("{}")
    f = d / "KeyConnect-0.9.0-arm64.AppImage"
    f.write_bytes(b"X" + f.read_bytes()[1:])
    r = py("check_release_set.py", str(d), "0.9.0")
    assert "unexpected: latest.json" in r.stdout and "SHA256SUMS mismatch: KeyConnect-0.9.0-arm64.AppImage" in r.stdout


def _server(d: Path, v: str, images: bool, gpg: bool = True) -> None:
    """Server files on top of the desktop set; SHA256SUMS rewritten over everything."""
    names = [f"keyconnect-server-{v}.tar.gz"] + (
        [f"keyconnect-server-images-{v}-{a}.tar.gz" for a in ("amd64", "arm64")] if images else []
    )
    for n in names:
        (d / n).write_bytes(n.encode())
        if gpg:
            (d / f"{n}.asc").write_text("asc")
    (d / "release-url.txt").write_text(f"https://github.com/o/r/releases/download/v{v}\n")
    files = [f for f in d.iterdir() if f.name.lower().startswith(("keyconnect-", "keyconnect_"))]
    files = [f for f in files if not f.name.endswith((".sig", ".asc"))]
    (d / "SHA256SUMS").write_text("".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in files))


def test_release_set_server_stages(tmp_path):
    """release-deployment "Server release artifacts": `--server bundle` (installers image: bundle, its .asc and the
    release URL) and `--server all` (GitHub release: also both offline image sets); each in SHA256SUMS."""
    d = tmp_path / "r"
    _release(d, "0.9.0")
    _server(d, "0.9.0", images=False)
    assert py("check_release_set.py", str(d), "0.9.0").returncode == 1  # desktop-only stage: server files unexpected
    assert py("check_release_set.py", str(d), "0.9.0", "--server", "bundle").returncode == 0
    r = py("check_release_set.py", str(d), "0.9.0", "--server", "all")
    assert "missing: keyconnect-server-images-0.9.0-arm64.tar.gz" in r.stdout
    _server(d, "0.9.0", images=True)
    assert py("check_release_set.py", str(d), "0.9.0", "--server", "all").returncode == 0, r.stdout
    (d / "SHA256SUMS").write_text(
        "".join(x + "\n" for x in (d / "SHA256SUMS").read_text().splitlines() if "amd64.tar" not in x)
    )
    r = py("check_release_set.py", str(d), "0.9.0", "--server", "all")
    assert "not in SHA256SUMS: keyconnect-server-images-0.9.0-amd64.tar.gz" in r.stdout


def test_release_set_server_without_gpg(tmp_path):
    d = tmp_path / "r"
    _release(d, "0.9.0", gpg=False)
    _server(d, "0.9.0", images=True, gpg=False)
    assert py("check_release_set.py", str(d), "0.9.0", "--no-gpg", "--server", "all").returncode == 0


# ---- chat completions families (4.29)


def _junit(tmp_path: Path, failed: list[str]) -> str:
    names = [f"test_one_openai_responses_entry_answers_every_family[{f}]" for f in ("claude", "kimi", "glm")]
    names += ["test_gemini_three_tool_turns_over_chat_completions"]
    cases = "".join(
        f'<testcase classname="test_families" name="{n}">{"<failure message='x'/>" if n in failed else ""}</testcase>'
        for n in names
    )
    p = tmp_path / "live.xml"
    p.write_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>")
    return str(p)


def test_failing_family_responses_run_is_listed_others_block(tmp_path):
    out = tmp_path / "families.json"
    kimi = "test_one_openai_responses_entry_answers_every_family[kimi]"
    r = py("conformance_families.py", _junit(tmp_path, [kimi]), str(out))
    assert r.returncode == 0 and json.loads(out.read_text()) == ["Kimi"], r.stdout
    r = py("conformance_families.py", _junit(tmp_path, []), str(out))
    assert r.returncode == 0 and json.loads(out.read_text()) == []
    r = py(
        "conformance_families.py",
        _junit(tmp_path, [kimi, "test_gemini_three_tool_turns_over_chat_completions"]),
        str(out),
    )
    assert r.returncode == 1 and "gemini_three" in r.stdout and json.loads(out.read_text()) == ["Kimi"]


# ---- collect-bundle.sh: Tauri bundle names -> release names


def _collect(tmp_path: Path, platform: str, arch: str, files: list[str]) -> set[str]:
    b = tmp_path / "bundle"
    for f in files:
        (b / f).parent.mkdir(parents=True, exist_ok=True)
        (b / f).write_text(f)
    out = tmp_path / "dist"
    script = SCRIPTS / "collect-bundle.sh"
    subprocess.run(["bash", str(script), str(b), platform, arch, "0.9.0", str(out)], check=True, capture_output=True)
    return {f.name for f in out.iterdir()}


def test_collect_bundle_macos_and_linux_release_names(tmp_path):
    mac = ["dmg/KeyConnect_0.9.0_aarch64.dmg", "macos/KeyConnect.app.tar.gz", "macos/KeyConnect.app.tar.gz.sig"]
    assert _collect(tmp_path / "m", "darwin", "arm64", mac) == {
        "KeyConnect-0.9.0-arm64.dmg",
        "KeyConnect-0.9.0-arm64.app.tar.gz",
        "KeyConnect-0.9.0-arm64.app.tar.gz.sig",
    }
    linux = ["appimage/KeyConnect_0.9.0_amd64.AppImage", "appimage/KeyConnect_0.9.0_amd64.AppImage.sig"]
    linux += ["deb/KeyConnect_0.9.0_amd64.deb"]
    assert _collect(tmp_path / "l", "linux", "x64", linux) == {
        "KeyConnect-0.9.0-x64.AppImage",
        "KeyConnect-0.9.0-x64.AppImage.sig",
        "keyconnect_0.9.0_amd64.deb",
    }


def test_macos_dmg_eject_waits_while_macos_still_holds_the_image(tmp_path):
    """Right after the app ran from the DMG `hdiutil detach` answers 16 (busy) for a moment: retried, with a limit."""
    script = (ROOT / ".github/scripts/macos-dmg-checks.sh").read_text()
    eject = re.search(r"^eject\(\) \{.*?^\}$", script, re.M | re.S)
    assert eject, "no eject() in macos-dmg-checks.sh"
    body = script.replace(eject.group(0), "")
    assert [line for line in body.splitlines() if "hdiutil detach" in line and not line.startswith("trap ")] == []

    def run(busy: int) -> tuple[int, int]:
        calls = tmp_path / f"calls-{busy}"
        calls.write_text("")
        stubs = (
            "sleep() { :; }\n"
            f'hdiutil() {{ echo x >> "{calls}"; [ "$(wc -l < "{calls}")" -gt {busy} ] || return 16; }}\n'
        )
        code = f"set -euo pipefail\nmnt=/x\n{stubs}{eject.group(0)}\neject"
        done = subprocess.run(["bash", "-c", code], capture_output=True, check=False)
        return done.returncode, len(calls.read_text().splitlines())

    assert run(0) == (0, 1)
    assert run(3) == (0, 4)
    assert run(99) == (1, 10)
