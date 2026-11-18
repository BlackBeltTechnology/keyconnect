"""L2 expand/contract compatibility (3.59 E167, 13.18 E498) through `.github/scripts/previous-api-compat.sh`, the
script the CI `stack` job runs with the previous release's api image. "Previous release" = this stack's api image
started as 0.9.0; "schema of the next release" = changes applied with psql on top of the migrated schema:
- expand (a NOT NULL column with a default on every KeyConnect table): the previous suite passes and its inserts
  succeed;
- contract too early (a column the previous api reads disappears; simulated by a reversible rename): the job fails.
"""

import os
import subprocess

import pytest
from kcstack import COMPOSE, IMAGE_TAG, ROOT

SCRIPT = ROOT / ".github/scripts/previous-api-compat.sh"
COLUMN = "kc_compat_next"
# the "previous release integration suite": smoke paths plus modules whose requests insert into KeyConnect tables
SUITE = [
    "tests/integration/test_stack_smoke.py",
    "tests/conformance/test_smoke.py",
    "tests/integration/test_sharing_api.py",
    "tests/integration/test_kpi_api.py",
]


def psql(query: str) -> str:
    cmd = [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "keyconnect", "-tAc", query]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


def tables() -> list[str]:
    rows = psql("select tablename from pg_tables where schemaname = 'public' and tablename <> 'alembic_version'")
    return rows.split()


def inserted() -> int:
    psql("select pg_sleep(1.5)")  # cumulative stats are flushed about once a second
    return int(psql("select coalesce(sum(n_tup_ins), 0) from pg_stat_user_tables where schemaname = 'public'"))


def compat(*suite: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "KC_STACK_UP": "1"}
    return subprocess.run(
        [str(SCRIPT), f"keyconnect/api:{IMAGE_TAG}", "0.9.0", *suite],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=1500,
        check=False,
    )


def api_version() -> str:
    raw = subprocess.run(
        [*COMPOSE, "exec", "-T", "keyconnect-api", "printenv", "KEYCONNECT_VERSION"],
        capture_output=True,
        text=True,
        check=False,
    )
    return raw.stdout.strip()


@pytest.fixture
def expanded(stack):
    names = tables()
    assert "settings" in names and "request_events" in names, names
    for t in names:
        psql(f"alter table \"{t}\" add column if not exists {COLUMN} text not null default 'next'")
    yield names
    for t in names:
        psql(f'alter table "{t}" drop column if exists {COLUMN}')


def test_previous_release_suite_passes_on_expanded_schema(expanded):
    before = inserted()
    run = compat(*SUITE)
    out = run.stdout + run.stderr
    assert run.returncode == 0, out[-4000:]
    assert "keyconnect-api 0.9.0 healthy" in out and " passed" in out and " failed" not in out, out[-2000:]
    assert inserted() > before  # the previous release's inserts succeeded with the new NOT NULL columns
    assert psql(f"select count(*) from settings where {COLUMN} <> 'next'") == "0"
    assert api_version() != "0.9.0"  # the script restored this build's api


@pytest.fixture
def contracted_too_early(stack):
    # the previous release reads settings.value at start (rollback guard) and on requests
    psql("alter table settings rename column value to value_dropped")
    yield
    psql("alter table settings rename column value_dropped to value")
    subprocess.run([*COMPOSE, "up", "-d", "--wait", "--no-deps", "--no-build", "keyconnect-api"], check=True)


def test_contract_before_next_release_fails_the_job(contracted_too_early):
    run = compat("tests/integration/test_stack_smoke.py")
    out = run.stdout + run.stderr
    assert run.returncode != 0, out[-3000:]
    assert "keyconnect-api 0.9.0 healthy" not in out or " failed" in out, out[-3000:]
    assert api_version() != "0.9.0"
