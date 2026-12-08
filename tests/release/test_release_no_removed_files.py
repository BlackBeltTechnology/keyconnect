"""modular-server-deployment 10.4: nothing outside history names the removed shipped stack (ops/compose*.yaml,
ops/caddy/, ops/.env.example) or the retired `server-smoke` job. History = the openspec archive, CHANGELOG, the
build log and research notes; `migrate` and its tests read old installs' files on purpose; release-notes.sh reads
older tags."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REMOVED = re.compile(
    r"compose\.(prod|test|staging|spike-[a-z-]*|release|restore-check)\.yaml|ops/caddy/|ops/\.env\.example|"
    r"ops/compose[.*]|server-smoke"
)
HISTORY = ("openspec/changes/archive/", "CHANGELOG.md", "docs/build-log/", "docs/research/", ".pi/")
READ_ON_PURPOSE = {
    "ops/deploy/kcdeploy/migrate.py",
    "ops/deploy/tests/test_migrate.py",
    ".github/scripts/release-notes.sh",
    "tests/release/test_release_server_bundle.py",  # an old install's .env in the migrate-from-bundle test
    "tests/release/test_release_no_removed_files.py",
    ".github/AGENTS.md",  # documents release-notes.sh's fallback for older tags (row scripts/release-notes.sh)
}


def test_no_reference_to_the_removed_stack():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    hits = []
    for rel in files:
        if rel.startswith(HISTORY) or rel in READ_ON_PURPOSE or not (ROOT / rel).is_file():
            continue
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        hits += [f"{rel}:{n}" for n, line in enumerate(text.splitlines(), 1) if REMOVED.search(line)]
    assert hits == []
