"""L2 audit retention: the keyconnect-api role cannot TRUNCATE or DELETE `audit_events`; only the purge role (made
by the backup job's `purge`) deletes, and only rows older than 1 year.

Task 10.71 (X322).
"""

import subprocess

from kcstack import COMPOSE, ROOT


def psql(sql: str, role: str = "postgres") -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            *COMPOSE,
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            role,
            "-d",
            "keyconnect",
            "-tA",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            sql,
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )


def aged(days: int) -> str:
    out = psql(
        "insert into audit_events (at, actor, action, source) values"
        f" (now() - interval '{days} days', 'websec-test', 'test.retention', 'system') returning id"
    )
    assert out.returncode == 0, out.stderr
    return out.stdout.strip().splitlines()[0]


def exists(row_id: str) -> bool:
    return psql(f"select count(*) from audit_events where id = {row_id}").stdout.strip() == "1"


def purge_job() -> None:
    r = subprocess.run(
        [*COMPOSE, "run", "--rm", "--no-deps", "backup", "purge"], capture_output=True, text=True, cwd=ROOT, check=False
    )
    assert r.returncode == 0, r.stderr


def test_api_role_cannot_truncate_or_delete(stack):
    purge_job()  # the backup service runs it at start; the stack may predate it
    young = aged(10)
    for sql in (
        "truncate audit_events",
        f"delete from audit_events where id = {young}",
        f"update audit_events set actor = 'x' where id = {young}",
    ):
        r = psql(sql, role="keyconnect")
        assert r.returncode != 0 and "permission denied" in r.stderr, (sql, r.stderr)
    assert exists(young)


def test_purge_role_deletes_only_rows_older_than_one_year(stack):
    purge_job()  # creates the purge role and its grants
    d364, d366 = aged(364), aged(366)
    as_purge = "set role keyconnect_audit_purge; "
    r = psql(as_purge + f"delete from audit_events where id = {d364}")
    assert r.returncode != 0 and "append-only" in r.stderr, r.stderr
    r = psql(as_purge + f"delete from audit_events where id = {d366}")
    assert r.returncode == 0, r.stderr
    assert exists(d364) and not exists(d366)
    again = aged(366)
    purge_job()
    assert exists(d364) and not exists(again)
