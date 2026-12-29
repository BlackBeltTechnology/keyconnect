"""Release-notes rollback line (release-deployment "Rollback guarded by backups").

Compares LiteLLM's Prisma migrations between the previous and the new pinned digest (directories of
`<name>/migration.sql`, extracted from the images by the release workflow) and the Postgres and Keycloak major
versions between releases. A destructive new migration, a Postgres/Keycloak major change, or a previous release
below .github/rollback-floor (KeyConnect's own contract step) means rollback is
"restore the pre-upgrade backup"; otherwise a version revert with `deploy.sh upgrade`.

Usage: rollback_notes.py --old-migrations D --new-migrations D --old-postgres V --new-postgres V
                         --old-keycloak V --new-keycloak V --previous X.Y.Z [--floor-file F]
"""

import argparse
import re
from pathlib import Path

DESTRUCTIVE = re.compile(
    r"\bDROP\s+(TABLE|COLUMN|TYPE|SCHEMA)\b|\bRENAME\s+(COLUMN\b|TO\b)|\bALTER\s+COLUMN\s+\S+\s+(SET\s+DATA\s+)?TYPE\b"
    r"|\bTRUNCATE\b|\bDELETE\s+FROM\b",
    re.IGNORECASE,
)


def new_migrations(old: Path, new: Path) -> list[Path]:
    seen = {p.parent.name for p in old.glob("*/migration.sql")}
    return sorted(p for p in new.glob("*/migration.sql") if p.parent.name not in seen)


def major(version: str) -> str:
    return version.split(".")[0]


def core(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split("-")[0].split("."))


def floor(path: Path) -> str:
    lines = [ln.split("#")[0].strip() for ln in path.read_text().splitlines()]
    return next(ln for ln in lines if ln)


def reasons(a: argparse.Namespace) -> list[str]:
    out = []
    lowest = floor(Path(a.floor_file))
    if core(a.previous) < core(lowest):
        out.append(f"KeyConnect {a.previous} cannot run on this release's database (oldest that can: {lowest})")
    for m in new_migrations(Path(a.old_migrations), Path(a.new_migrations)):
        for n, line in enumerate(m.read_text().splitlines(), 1):
            if DESTRUCTIVE.search(line.split("--")[0]):
                out.append(f"LiteLLM migration `{m.parent.name}` line {n} is destructive: `{line.strip()}`")
    if major(a.old_postgres) != major(a.new_postgres):
        out.append(f"Postgres major {major(a.old_postgres)} -> {major(a.new_postgres)}")
    if major(a.old_keycloak) != major(a.new_keycloak):
        out.append(f"Keycloak major {major(a.old_keycloak)} -> {major(a.new_keycloak)}")
    return out


def notes(a: argparse.Namespace) -> str:
    r = reasons(a)
    if not r:
        return (
            "### Rollback\nSet `KEYCONNECT_VERSION` back to the previous version in your setup and run "
            "`deploy.sh upgrade <setup.toml>`.\n"
        )
    lines = "".join(f"- {x}\n" for x in r)
    return f"### Rollback\n**Rollback: restore the pre-upgrade backup** (a version revert is not safe):\n{lines}"


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    keys = ("old-migrations", "new-migrations", "old-postgres", "new-postgres", "old-keycloak", "new-keycloak")
    for k in (*keys, "previous"):
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--floor-file", default=Path(__file__).resolve().parents[1] / "rollback-floor")
    print(notes(p.parse_args()), end="")
