#!/usr/bin/env python3
"""Stamp one release version into every version location (release.yml `stamp`, release-deployment "Tag-driven
release"). Offline, deterministic, idempotent: regex edits only; lockfiles change only the workspace packages' own
version entries (no re-resolve).

  set-version.py [--root DIR] [--write] <X.Y.Z[-pre]>   rewrite every location (prints the changed files)
  set-version.py [--root DIR] --check <X.Y.Z[-pre]>     exit 1 unless every location holds that version
  set-version.py ... --changelog SUBJECTS [--date D]    also add `## X.Y.Z (D)` to CHANGELOG.md from the subject
                                                        lines in SUBJECTS (`-` = stdin) unless a section exists

Python locations (pyproject, uv.lock, __version__, openapi.json from __version__) take the PEP 440 form of a
pre-release (0.2.0-rc.1 -> 0.2.0rc1); every other location the SemVer form.
"""

from __future__ import annotations

import argparse
import datetime
import re
import sys
from pathlib import Path

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.]+))?$")
PEP440_PRE = {"a": "a", "alpha": "a", "b": "b", "beta": "b", "c": "rc", "rc": "rc", "pre": "rc", "preview": "rc"}


def pep440(version: str) -> str:
    m = SEMVER.match(version)
    if not m:
        raise ValueError(f"not a SemVer release version: {version!r}")
    base, pre = ".".join(m.group(1, 2, 3)), m.group(4)
    if pre is None:
        return base
    p = re.fullmatch(r"([a-z]+)\.?(\d*)", pre)
    if not p or (p.group(1) not in PEP440_PRE and p.group(1) not in ("dev", "post")):
        raise ValueError(f"pre-release {pre!r} has no PEP 440 form (use alpha.N, beta.N, rc.N, dev.N or post.N)")
    tag, n = p.group(1), p.group(2) or "0"
    return f"{base}.{tag}{n}" if tag in ("dev", "post") else f"{base}{PEP440_PRE[tag]}{n}"


def _toml_section(section: str) -> str:
    # `version = "..."` inside the first [section] table (before the next table header)
    return rf'(?m)(^\[{section}\]\n(?:(?!\[)[^\n]*\n)*?version = ")([^"]*)(")'


def _lock_entry(name: str) -> str:
    return rf'(?m)(^\[\[package\]\]\nname = "{re.escape(name)}"\nversion = ")([^"]*)(")'


def _npm_lock(name: str) -> str:
    return rf'("name": "{re.escape(name)}",\n\s*"version": ")([^"]*)(")'


JSON_TOP = r'(?m)(^  "version": ")([^"]*)(")'
PY_VERSION = r'(?m)(^__version__ = ")([^"]*)(")'

# (path, regex with groups prefix/value/suffix, expected match count, python form?)
LOCATIONS: list[tuple[str, str, int, bool]] = [
    ("client/src-tauri/tauri.conf.json", JSON_TOP, 1, False),
    ("client/src-tauri/Cargo.toml", _toml_section("package"), 1, False),
    ("client/src-tauri/Cargo.lock", _lock_entry("keyconnect-desktop"), 1, False),
    ("client/package.json", JSON_TOP, 1, False),
    ("client/package-lock.json", _npm_lock("keyconnect-desktop"), 2, False),
    ("client/pi-provider/package.json", JSON_TOP, 1, False),
    ("server/web/package.json", JSON_TOP, 1, False),
    ("server/web/package-lock.json", _npm_lock("keyconnect-web"), 2, False),
    ("docs/deploy/examples/single-host/setup.toml", r'(?m)(^KEYCONNECT_VERSION = ")([^"]*)(")', 1, False),
    ("pyproject.toml", _toml_section("project"), 1, True),
    ("server/api/pyproject.toml", _toml_section("project"), 1, True),
    ("server/plugin/pyproject.toml", _toml_section("project"), 1, True),
    ("uv.lock", _lock_entry("keyconnect"), 1, True),
    ("uv.lock", _lock_entry("keyconnect-api"), 1, True),
    ("uv.lock", _lock_entry("keyconnect-plugin"), 1, True),
    ("server/api/src/keyconnect_api/__init__.py", PY_VERSION, 1, True),
    ("server/plugin/src/keyconnect_plugin/__init__.py", PY_VERSION, 1, True),
    ("server/api/openapi.json", r'("info": \{[^{}]*?"version": ")([^"]*)(")', 1, True),
]

# Tracked files that contain the version without being a location (history, third-party crates and packages).
NOT_LOCATIONS = {
    "CHANGELOG.md",
    "tests/spikes/tauri/app/src-tauri/Cargo.lock",
    "tests/conformance/package-lock.json",  # partial-json shares the version number
    "client/pi-provider-tests/package.json",  # test package: own version, may pin or share the number
    "client/pi-provider-tests/package-lock.json",
    "openspec/specs/release-deployment/spec.md",  # scenarios name example release versions
    ".github/rollback-floor",  # the oldest release that can run on this schema, not the version being built
    "tests/release/test_release_set_version.py",  # fixture versions
    # history: these name the release a fix or an upgrade note refers to, not the version being built
    "client/RELEASE-CHECKLIST.md",
    "docs/deploy.md",
    "docs/members/desktop-app.md",
    "ops/litellm/Dockerfile",
    "server/plugin/src/keyconnect_plugin/compat/prompt_cache.py",
    "server/plugin/tests/unit/test_compat_wire.py",
}


def _matches(text: str, path: str, pattern: str, count: int) -> list[re.Match[str]]:
    found = list(re.finditer(pattern, text))
    if len(found) != count:
        entries = "entry" if count == 1 else "entries"
        raise SystemExit(f"set-version: {path}: expected {count} version {entries}, found {len(found)}")
    return found


def _write(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:  # LF kept on Windows too
        f.write(text)


def stamp(root: Path, version: str) -> list[str]:
    forms = {False: version, True: pep440(version)}
    texts: dict[str, str] = {}
    for path, pattern, count, py in LOCATIONS:
        text = texts.get(path) or (root / path).read_text(encoding="utf-8")
        _matches(text, path, pattern, count)
        form = forms[py]
        texts[path] = re.sub(pattern, lambda m, form=form: m.group(1) + form + m.group(3), text)
    changed = []
    for path, text in texts.items():
        if (root / path).read_text(encoding="utf-8") != text:
            _write(root / path, text)
            changed.append(path)
    return changed


def check(root: Path, version: str) -> list[str]:
    forms = {False: version, True: pep440(version)}
    bad = []
    for path, pattern, count, py in LOCATIONS:
        for m in _matches((root / path).read_text(encoding="utf-8"), path, pattern, count):
            if m.group(2) != forms[py]:
                bad.append(f"{path}: {m.group(2)} (want {forms[py]})")
    return bad


def changelog(root: Path, version: str, subjects: list[str], date: str) -> bool:
    """Name `## Unreleased` `## <version> (<date>)`, or without one add that section with one bullet per subject after
    the title; keep an existing section. A pre-release leaves `## Unreleased` for the version itself."""
    path = root / "CHANGELOG.md"
    text = path.read_text(encoding="utf-8") if path.exists() else "# Changelog\n"
    if re.search(rf"(?m)^## v?{re.escape(version)}(?:\s|$)", text):
        return False
    if re.search(r"(?m)^## Unreleased$", text):
        if "-" in version:
            return False
        _write(path, re.sub(r"(?m)^## Unreleased$", f"## {version} ({date})", text, count=1))
        return True
    bullets = "\n".join(f"- {s.strip()}" for s in subjects if s.strip()) or "- No changes listed."
    section = f"## {version} ({date})\n\n{bullets}\n\n"
    m = re.search(r"(?m)^## ", text)
    if m:
        text = text[: m.start()] + section + text[m.start() :]
    else:
        text = text.rstrip("\n") + "\n\n" + section.rstrip("\n") + "\n"
    _write(path, text)
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify only")
    mode.add_argument("--write", action="store_true", help="rewrite (the default)")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument("--changelog", metavar="SUBJECTS", help="subject lines file ('-' = stdin)")
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()  # noqa: UP017 - Python < 3.11 too
    ap.add_argument("--date", default=today)
    args = ap.parse_args(argv)
    try:
        pep440(args.version)
    except ValueError as e:
        print(f"set-version: {e}", file=sys.stderr)
        return 2
    if args.check:
        bad = check(args.root, args.version)
        for line in bad:
            print(f"set-version: {line}", file=sys.stderr)
        if not bad:
            print(f"set-version: every location is {args.version}")
        return 1 if bad else 0
    for path in stamp(args.root, args.version):
        print(path)
    if args.changelog:
        src = sys.stdin if args.changelog == "-" else open(args.changelog, encoding="utf-8")
        with src:
            if changelog(args.root, args.version, src.read().splitlines(), args.date):
                print("CHANGELOG.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
