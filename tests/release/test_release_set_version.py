"""`.github/scripts/set-version.py` (release-deployment "Tag-driven release"): one version into every location,
offline and idempotent, lockfiles only the workspace packages' own entries; `--check`; CHANGELOG section from the
commit subjects; every tracked file holding the current version is a location or a named non-location."""

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github/scripts/set-version.py"

_spec = importlib.util.spec_from_file_location("set_version", SCRIPT)
sv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sv)

OLD = "0.4.2"
PYPROJECT = '[project]\nname = "{name}"\nversion = "0.4.2"\nrequires-python = ">=3.13"\n\n[tool.x]\nversion = "9"\n'
NPM = '{{\n  "name": "{name}",\n  "version": "0.4.2",\n  "dependencies": {{\n    "dep": "^0.4.2"\n  }}\n}}\n'
NPM_LOCK = (
    '{{\n  "name": "{name}",\n  "version": "0.4.2",\n  "lockfileVersion": 3,\n  "packages": {{\n    "": {{\n'
    '      "name": "{name}",\n      "version": "0.4.2"\n    }},\n    "node_modules/dep": {{\n'
    '      "version": "0.4.2"\n    }}\n  }}\n}}\n'
)


def lock(*names: str) -> str:
    entries = [f'[[package]]\nname = "{n}"\nversion = "0.4.2"\nsource = {{ editable = "x" }}\n' for n in names]
    third_party = '[[package]]\nname = "dep"\nversion = "0.4.2"\nsource = { registry = "https://x" }\n'
    return "version = 1\n\n" + "\n".join([third_party, *entries])


FIXTURE = {
    "client/src-tauri/tauri.conf.json": (
        '{\n  "productName": "K",\n  "version": "0.4.2",\n  "app": {\n    "version": "x"\n  }\n}\n'
    ),
    "client/src-tauri/Cargo.toml": (
        '[package]\nname = "keyconnect-desktop"\nversion = "0.4.2"\n\n[dependencies]\ndep = { version = "0.4.2" }\n'
    ),
    "client/src-tauri/Cargo.lock": lock("keyconnect-desktop"),
    "client/package.json": NPM.format(name="keyconnect-desktop"),
    "client/package-lock.json": NPM_LOCK.format(name="keyconnect-desktop"),
    "client/pi-provider/package.json": NPM.format(name="@blackbelt-technology/pi-keyconnect"),
    "server/web/package.json": NPM.format(name="keyconnect-web"),
    "server/web/package-lock.json": NPM_LOCK.format(name="keyconnect-web"),
    "docs/deploy/examples/single-host/setup.toml": (
        '[settings]\nKEYCONNECT_VERSION = "0.4.2"\n# KEYCONNECT_MIN_APP_VERSION = "0.4.2"\n'
    ),
    "pyproject.toml": PYPROJECT.format(name="keyconnect"),
    "server/api/pyproject.toml": PYPROJECT.format(name="keyconnect-api"),
    "server/plugin/pyproject.toml": PYPROJECT.format(name="keyconnect-plugin"),
    "uv.lock": lock("keyconnect", "keyconnect-api", "keyconnect-plugin"),
    "server/api/src/keyconnect_api/__init__.py": '"""api."""\n\n__version__ = "0.4.2"\n',
    "server/plugin/src/keyconnect_plugin/__init__.py": '"""plugin."""\n\n__version__ = "0.4.2"\n',
    "server/api/openapi.json": (
        '{\n  "components": {\n    "x": {\n      "version": "0.4.2"\n    }\n  },\n'
        '  "info": {\n    "title": "keyconnect-api",\n    "version": "0.4.2"\n  }\n}\n'
    ),
    "CHANGELOG.md": "# Changelog\n\n## 0.4.2\n\n- older\n",
}


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for rel, text in FIXTURE.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    return tmp_path


def run(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, input=stdin, check=False
    )


def changed_lines(before: str, after: str) -> list[tuple[str, str]]:
    return [(a, b) for a, b in zip(before.splitlines(), after.splitlines(), strict=True) if a != b]


def test_stamps_every_location_and_nothing_else(tree: Path):
    assert set(FIXTURE) - {"CHANGELOG.md"} == {p for p, *_ in sv.LOCATIONS}
    r = run("--root", str(tree), "1.2.3")
    assert r.returncode == 0, r.stderr
    assert set(r.stdout.split()) == set(FIXTURE) - {"CHANGELOG.md"}
    expected_lines = {p: 0 for p in FIXTURE}
    for path, _, count, _ in sv.LOCATIONS:
        expected_lines[path] += count
    for rel, before in FIXTURE.items():
        diff = changed_lines(before, (tree / rel).read_text())
        assert len(diff) == expected_lines[rel], (rel, diff)  # lockfiles: only the workspace packages' entries
        assert all(a.replace(OLD, "1.2.3") == b for a, b in diff), (rel, diff)
    assert 'dep = { version = "0.4.2" }' in (tree / "client/src-tauri/Cargo.toml").read_text()
    assert json.loads((tree / "server/api/openapi.json").read_text())["components"]["x"]["version"] == OLD
    assert run("--root", str(tree), "--check", "1.2.3").returncode == 0


def test_idempotent(tree: Path):
    assert run("--root", str(tree), "2.0.0").returncode == 0
    snapshot = {rel: (tree / rel).read_bytes() for rel in FIXTURE}
    r = run("--root", str(tree), "--write", "2.0.0")
    assert r.returncode == 0 and r.stdout == ""
    assert snapshot == {rel: (tree / rel).read_bytes() for rel in FIXTURE}


def test_check_names_every_disagreeing_location(tree: Path):
    r = run("--root", str(tree), "--check", "1.2.3")
    assert r.returncode == 1
    assert len(r.stderr.strip().splitlines()) == sum(count for _, _, count, _ in sv.LOCATIONS)
    (tree / "client/package.json").write_text(NPM.format(name="keyconnect-desktop").replace(OLD, "1.2.3"))
    r = run("--root", str(tree), "--check", OLD)
    assert r.returncode == 1 and r.stderr.strip() == "set-version: client/package.json: 1.2.3 (want 0.4.2)"


def test_prerelease_takes_the_pep440_form_in_python_locations(tree: Path):
    assert run("--root", str(tree), "0.5.0-rc.1").returncode == 0
    assert 'version = "0.5.0rc1"' in (tree / "uv.lock").read_text()
    assert '__version__ = "0.5.0rc1"' in (tree / "server/api/src/keyconnect_api/__init__.py").read_text()
    assert '"version": "0.5.0rc1"' in (tree / "server/api/openapi.json").read_text()
    assert '"version": "0.5.0-rc.1"' in (tree / "client/src-tauri/tauri.conf.json").read_text()
    assert 'version = "0.5.0-rc.1"' in (tree / "client/src-tauri/Cargo.lock").read_text()
    assert run("--root", str(tree), "--check", "0.5.0-rc.1").returncode == 0


@pytest.mark.parametrize(
    ("semver", "pep"),
    [("1.2.3", "1.2.3"), ("1.2.3-rc.2", "1.2.3rc2"), ("1.2.3-beta.1", "1.2.3b1"), ("1.2.3-alpha", "1.2.3a0"),
     ("1.2.3-dev.4", "1.2.3.dev4")],
)  # fmt: skip
def test_pep440(semver: str, pep: str):
    assert sv.pep440(semver) == pep


@pytest.mark.parametrize("bad", ["1.2", "v1.2.3", "1.2.3-nightly.20260101", "1.2.3-rc.1.2"])
def test_bad_versions_are_refused_before_any_edit(tree: Path, bad: str):
    r = run("--root", str(tree), bad)
    assert r.returncode == 2 and "set-version:" in r.stderr
    assert all((tree / rel).read_text() == text for rel, text in FIXTURE.items())


def test_a_drifted_location_fails_loudly(tree: Path):
    (tree / "uv.lock").write_text(lock("keyconnect", "keyconnect-api"))  # keyconnect-plugin entry gone
    r = run("--root", str(tree), "1.2.3")
    assert r.returncode != 0 and "uv.lock: expected 1 version entry, found 0" in r.stderr
    assert (tree / "client/package.json").read_text() == FIXTURE["client/package.json"]  # nothing half-written


def test_unreleased_section_becomes_the_version(tree: Path):
    """Notes written before the release are the release's notes; a pre-release leaves them for the version itself."""
    log = tree / "CHANGELOG.md"
    log.write_text("# Changelog\n\n## Unreleased\n\n- mine\n\n## 0.4.0 (2026-11-01)\n\n- old\n")
    before = log.read_text()
    args = ("--changelog", "-", "--date", "2026-12-01")
    assert run("--root", str(tree), "0.5.0-rc.1", *args, stdin="feat: a\n").returncode == 0
    assert log.read_text() == before
    assert run("--root", str(tree), "0.5.0", *args, stdin="feat: a\n").returncode == 0
    assert log.read_text() == before.replace("## Unreleased", "## 0.5.0 (2026-12-01)")


def test_changelog_section_from_subjects_unless_present(tree: Path):
    r = run("--root", str(tree), "0.5.0", "--changelog", "-", "--date", "2026-12-01", stdin="feat: a\n\nfix: b\n")
    assert r.returncode == 0 and "CHANGELOG.md" in r.stdout.split()
    text = (tree / "CHANGELOG.md").read_text()
    assert text == "# Changelog\n\n## 0.5.0 (2026-12-01)\n\n- feat: a\n- fix: b\n\n## 0.4.2\n\n- older\n"
    r = run("--root", str(tree), "0.5.0", "--changelog", "-", "--date", "2026-12-02", stdin="other\n")
    assert r.returncode == 0 and r.stdout == ""
    assert (tree / "CHANGELOG.md").read_text() == text  # an existing section is kept (re-run, hand-written notes)


def test_every_tracked_file_with_the_current_version_is_covered(tmp_path: Path):
    """A new version location cannot be missed: every tracked file containing the current version is a set-version
    location or a named non-location; --check passes on the repo; stamping a copy of the real files changes exactly
    the counted entries (no third-party lock entry that shares the version)."""
    current = json.loads((ROOT / "client/src-tauri/tauri.conf.json").read_text())["version"]
    assert run("--check", current).returncode == 0
    word = rf"(?<![\w.-]){re.escape(current)}(?![\w-]|\.\d)"
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    holders = set()
    for rel in tracked.decode().split("\0"):
        p = ROOT / rel
        # .pi/, openspec changes (open or archived) and mockups are history or sample data (they name versions they
        # ran against or show), not locations
        if rel.startswith((".pi/", "openspec/changes/", "mockups/")) or not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if re.search(word, text):
            holders.add(rel)
    locations = {p for p, *_ in sv.LOCATIONS}
    assert holders - locations - sv.NOT_LOCATIONS == set(), "new version location: add it to set-version.py"
    assert locations <= holders
    for rel in locations:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    assert run("--root", str(tmp_path), "98.76.54").returncode == 0
    for rel in locations:
        want = sum(count for p, _, count, _ in sv.LOCATIONS if p == rel)
        assert len(changed_lines((ROOT / rel).read_text(), (tmp_path / rel).read_text())) == want, rel
    assert run("--root", str(tmp_path), "--check", "98.76.54").returncode == 0
