#!/usr/bin/env python3
"""Map changed files to the user doc pages that describe them (group-admins-and-admin-plugin 6.12).

Usage: ops/docs-impact.py [BASE] [--reviewed PAGE ...]   (default BASE: HEAD; compares the working tree, staged and
unstaged, to BASE). --reviewed marks a page that was re-read and is still correct, so it passes without an edit.
Prints one line per affected doc page with the changed files behind it, and exits 1 when a page is affected but
was not changed in the same diff, so the docs-sync agent (and a human) know exactly what to re-read. Exit 0: the
docs are already part of the change, or nothing user-facing changed. Deterministic: a fixed path-prefix table.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SHARING_APP = ["docs/members/sharing.md", "docs/members/desktop-app.md"]
APP_CONCEPTS = ["docs/members/desktop-app.md", "docs/get-started/concepts.md"]

# (source path prefix, doc pages that describe it). Keep in step with docs/AGENTS.md.
MAP: list[tuple[str, list[str]]] = [
    ("server/web/src/plugin/", ["docs/admins/plugin.md"]),
    ("mockups/admin-surfaces/js/plugin", ["docs/admins/plugin.md", "docs/group-admins/index.md"]),
    ("server/plugin/src/keyconnect_plugin/routing.py", ["docs/get-started/concepts.md", "docs/members/sharing.md"]),
    ("server/plugin/src/keyconnect_plugin/quota.py", ["docs/get-started/concepts.md", "docs/members/sharing.md"]),
    ("server/api/src/keyconnect_api/identity/", ["docs/group-admins/index.md", "docs/admins/plugin.md"]),
    ("server/api/src/keyconnect_api/security/gate.py", ["docs/admins/litellm.md"]),
    ("server/api/src/keyconnect_api/sharing/", ["docs/members/sharing.md"]),
    ("server/api/src/keyconnect_api/routes/web/keys.py", ["docs/members/api-keys.md"]),
    ("server/api/src/keyconnect_api/routes/web/accounts.py", SHARING_APP),
    ("server/api/src/keyconnect_api/accounts/providers", APP_CONCEPTS),
    ("server/api/src/keyconnect_api/litellm_admin/", ["docs/admins/litellm.md"]),
    ("server/api/src/keyconnect_api/audit.py", ["docs/admins/plugin.md", "docs/group-admins/index.md"]),
    ("server/web/src/views/group.js", ["docs/group-admins/index.md"]),
    ("server/web/src/views/order-editor.js", ["docs/group-admins/index.md"]),
    ("server/api/src/keyconnect_api/routes/web/group", ["docs/group-admins/index.md"]),
    ("server/web/src/views/", ["docs/members/index.md", "docs/members/api-keys.md", "docs/members/sharing.md"]),
    ("server/web/src/components/", ["docs/members/index.md"]),
    ("client/src-tauri/", ["docs/members/desktop-app.md"]),
    ("client/ui/", ["docs/members/desktop-app.md"]),
    ("ops/keycloak/", ["docs/passkeys.md", "docs/get-started/first-admin.md", "docs/admins/index.md"]),
    ("ops/litellm/config.yaml", ["docs/admins/litellm.md", "docs/admins/index.md"]),
    ("ops/deploy/", ["docs/deploy.md", "docs/get-started/install.md"]),
    ("docs/deploy/examples/", ["docs/deploy/examples/README.md", "docs/get-started/install.md"]),
    ("ops/dev-env.sh", ["docs/get-started/install.md"]),
    ("openspec/specs/", ["docs/get-started/concepts.md"]),
]


def changed(base: str) -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", base], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    new = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    return sorted(set(out + new))


def user_facing(f: str) -> bool:
    name = f.rsplit("/", 1)[-1]
    return not (name.endswith("AGENTS.md") or "/tests/" in f or "/__tests__/" in f or name.startswith("test_"))


def main() -> int:
    args = sys.argv[1:]
    reviewed = set(args[args.index("--reviewed") + 1 :]) if "--reviewed" in args else set()
    positional = args[: args.index("--reviewed")] if "--reviewed" in args else args
    files = [f for f in changed(positional[0] if positional else "HEAD") if user_facing(f)]
    touched = {f for f in files if f.startswith("docs/") or f == "README.md"}
    pages: dict[str, set[str]] = {}
    for f in files:
        for prefix, docs in MAP:
            if f.startswith(prefix):
                for d in docs:
                    pages.setdefault(d, set()).add(f)
    stale = 0
    for page in sorted(pages):
        mark = "updated" if page in touched else "reviewed" if page in reviewed else "CHECK"
        stale += mark == "CHECK"
        print(f"{mark:8} {page}  <- {', '.join(sorted(pages[page]))}")
    if not pages:
        print("no user-facing source changed")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
