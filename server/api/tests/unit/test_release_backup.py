"""L1: backup retention in ops/backup/backup.sh (`prune`): 14 daily + 8 weekly complete dump sets (task 13.24)."""

import datetime as dt
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "ops/backup/backup.sh"
DBS = ("litellm", "keyconnect", "keycloak")


def _ts(t: dt.datetime) -> str:
    return t.strftime("%Y%m%dT%H%M%SZ")


def _dump(d: Path, t: dt.datetime, dbs: tuple[str, ...] = DBS) -> None:
    for db in dbs:
        (d / f"{db}-{_ts(t)}.dump.age").write_bytes(b"x")


def _prune(d: Path) -> set[str]:
    env = {**os.environ, "BACKUP_DIR": str(d), "BACKUP_AGE_RECIPIENT": "age1test"}
    # bash, not `sh`: the image's busybox ash has pipefail, Debian/Ubuntu's dash (sh on CI runners) does not
    subprocess.run(["bash", str(SCRIPT), "prune"], env=env, check=True, capture_output=True, timeout=30)
    kept = {p.name.split("-", 1)[1].removesuffix(".dump.age") for p in d.glob("*.dump.age")}
    for ts in kept:  # a set is kept or removed as a whole
        assert all((d / f"{db}-{ts}.dump.age").exists() for db in DBS)
    return kept


def test_120_days_leave_14_daily_and_8_weekly(tmp_path):
    start = dt.datetime(2026, 1, 1, 2, 0, tzinfo=dt.UTC)
    nights = [start + dt.timedelta(days=i) for i in range(120)]
    for t in nights:
        _dump(tmp_path, t)
    (tmp_path / "notes.txt").write_text("operator file")
    kept = _prune(tmp_path)
    daily = {_ts(t) for t in nights[-14:]}
    assert daily <= kept and len(kept) == 22
    weekly = sorted(kept - daily)
    for ts in weekly:  # each weekly is the first dump of its ISO week (all Mondays here)
        assert dt.datetime.strptime(ts, "%Y%m%dT%H%M%SZ").isoweekday() == 1
    assert (tmp_path / "notes.txt").exists()
    assert _prune(tmp_path) == kept  # idempotent


def test_weekly_is_first_successful_dump_of_the_iso_week(tmp_path):
    # Week 10 of 2026: Mon 2 Mar failed (one file only), Tue 3 Mar succeeded; 20 later nights push both out of
    # the dailies.
    _dump(tmp_path, dt.datetime(2026, 3, 2, 2, 0), dbs=("litellm",))
    tue = dt.datetime(2026, 3, 3, 2, 0)
    _dump(tmp_path, tue)
    _dump(tmp_path, dt.datetime(2026, 3, 4, 2, 0))
    for i in range(20):
        _dump(tmp_path, dt.datetime(2026, 3, 9, 2, 0) + dt.timedelta(days=i))
    kept = _prune(tmp_path)
    assert _ts(tue) in kept and "20260304T020000Z" not in kept
    assert not list(tmp_path.glob("*20260302T020000Z*"))  # incomplete set removed


def test_sunday_and_monday_around_midnight_are_different_weeks(tmp_path):
    sun = dt.datetime(2026, 3, 8, 23, 30)  # ISO week 10
    mon = dt.datetime(2026, 3, 9, 0, 30)  # ISO week 11
    sat = dt.datetime(2026, 3, 7, 2, 0)  # week 10, earlier than Sunday
    for t in (sat, sun, mon):
        _dump(tmp_path, t)
    for i in range(16):
        _dump(tmp_path, dt.datetime(2026, 3, 20, 2, 0) + dt.timedelta(days=i))
    kept = _prune(tmp_path)
    assert _ts(sat) in kept and _ts(sun) not in kept  # Sunday belongs to the earlier week (Saturday first)
    assert _ts(mon) in kept  # Monday starts the next week


def test_postgres_address_comes_from_pghost_only(tmp_path):
    """modular-server-deployment 6.2: no hard-coded host; dumping without PGHOST fails naming it."""
    text = SCRIPT.read_text()
    assert "-h postgres" not in text and "-h " not in text
    env = {k: v for k, v in os.environ.items() if k != "PGHOST"}
    env |= {"BACKUP_DIR": str(tmp_path), "BACKUP_AGE_RECIPIENT": "age1test"}
    r = subprocess.run(["bash", str(SCRIPT), "now"], env=env, check=False, capture_output=True, text=True, timeout=30)
    assert r.returncode != 0 and "PGHOST" in r.stderr
