"""Run Alembic programmatically (no alembic.ini): `upgrade_head(url)` is the `migrate` job.

Rollback guard (release-deployment "Expand and contract migrations"): `settings` key `schema.release` holds the
newest KeyConnect version that migrated this database. The previous minor version runs on that schema (its
`migrate` finds an Alembic revision it does not know and leaves the schema as is); a version more than one minor
below refuses to migrate (`migrate` exits non-zero, so keyconnect-api never starts) and keyconnect-api refuses to
start (`guard_start`, a registered service) with "rollback beyond one minor; restore the backup".
Version `dev` (or anything not `MAJOR.MINOR.PATCH[-pre]`) neither records nor checks.
"""

import asyncio
import json
import re

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from .. import settings as settings_mod
from . import sync_url

SCRIPT_LOCATION = "keyconnect_api.db:migrations"
RELEASE_KEY = "schema.release"
_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.]+)?$")


class RollbackRefused(RuntimeError):
    def __init__(self, version: str, release: str):
        super().__init__(f"rollback beyond one minor; restore the backup (this is {version}, schema of {release})")


def config(url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", SCRIPT_LOCATION)
    cfg.set_main_option("sqlalchemy.url", sync_url(url).replace("%", "%%"))
    return cfg


def _parse(version: str) -> tuple[int, int, int] | None:
    m = _SEMVER.match(version)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def _stored_release(conn: sa.Connection) -> str | None:
    if not sa.inspect(conn).has_table("settings"):
        return None
    row = conn.execute(sa.text("select value->>'version' from settings where key = :k"), {"k": RELEASE_KEY}).first()
    return row[0] if row else None


def _check(version: str, release: str | None) -> None:
    v, r = _parse(version), _parse(release or "")
    if v is None or r is None:
        return
    if v[0] < r[0] or (v[0] == r[0] and v[1] < r[1] - 1):
        raise RollbackRefused(version, str(release))


def check_rollback(url: str, version: str) -> None:
    engine = sa.create_engine(sync_url(url))
    try:
        with engine.connect() as conn:
            _check(version, _stored_release(conn))
    finally:
        engine.dispose()


def upgrade_head(url: str, version: str | None = None) -> None:
    version = settings_mod.load().version if version is None else version
    cfg = config(url)
    known = {s.revision for s in ScriptDirectory.from_config(cfg).walk_revisions()}
    engine = sa.create_engine(sync_url(url))
    try:
        with engine.connect() as conn:
            _check(version, _stored_release(conn))
            current = MigrationContext.configure(conn).get_current_heads()
        if any(rev not in known for rev in current):
            print(f"migrate: schema {current} is from a newer release; left as is")
        else:
            command.upgrade(cfg, "head")
        new = _parse(version)
        if new is None:
            return
        with engine.begin() as conn:
            stored = _parse(_stored_release(conn) or "")
            if stored is None or new[:3] > stored[:3]:
                conn.execute(
                    sa.text(
                        "insert into settings (key, value, updated_at) values (:k, cast(:v as jsonb), now())"
                        " on conflict (key) do update set value = excluded.value, updated_at = now()"
                    ),
                    {"k": RELEASE_KEY, "v": json.dumps({"version": version})},
                )
    finally:
        engine.dispose()


async def guard_start() -> None:
    """keyconnect-api startup check (services registry): raise to stop the process on a too-old version."""
    s = settings_mod.load()
    if s.database_url:
        await asyncio.to_thread(check_rollback, s.database_url, s.version)


async def guard_stop() -> None:
    return None


def downgrade_base(url: str) -> None:
    command.downgrade(config(url), "base")
