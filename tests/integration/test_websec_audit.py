"""L2 audit retention: the keyconnect-api role cannot TRUNCATE or DELETE `audit_events`; only the purge role (made
by the backup job's `purge`) deletes, and only rows older than 1 year.

Tasks 10.71 (X322), 10.72 (X323: a Keycloak console change is audited with the acting admin).
"""

import json
import subprocess

from kcstack import COMPOSE, KEYCLOAK_ADMIN, ROOT, wait_until
from test_sync_events import full_sync, kc, mirror_group, new_group, new_user, rkc  # noqa: F401 (fixtures)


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


def membership_rows(uid: str) -> list[dict]:
    out = psql(
        "select coalesce(json_agg(json_build_object('actor', actor, 'source', source, 'before', before,"
        f" 'after', after) order by id), '[]') from audit_events where action = 'membership.change'"
        f" and object_id = '{uid}'"
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip())


def admin_user_id(kc, stack) -> str:  # noqa: F811
    """The acting admin (bootstrap admin, master realm): Keycloak's `authDetails.userId` of its admin events."""
    name = stack.get("KC_BOOTSTRAP_ADMIN_USERNAME", "bootstrap-admin")
    r = kc.get(f"{KEYCLOAK_ADMIN}/admin/realms/master/users", params={"username": name, "exact": "true"})
    r.raise_for_status()
    return r.json()[0]["id"]


def test_console_group_add_is_audited_with_the_admin(stack, kc, rkc):  # noqa: F811
    """X323: an admin adds Ben to "data" in the Keycloak console -> 1 row: actor = that admin, before/after group,
    source keycloak."""
    admin_id = admin_user_id(kc, stack)
    data = new_group(kc, "data")
    ben = new_user(kc, "ben")
    full_sync()  # Ben known without a group (a user creation sends no event)
    known = len(membership_rows(ben))
    kc.put(f"/users/{ben}/groups/{data}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, ben) == ("one", data), 15)
    assert wait_until(lambda: len(membership_rows(ben)) > known, 15)
    rows = membership_rows(ben)[known:]
    assert len(rows) == 1, rows  # exactly one row for the group add
    row = rows[0]
    assert (row["actor"], row["source"]) == (admin_id, "keycloak")
    assert ((row["before"] or {}).get("group_id"), row["after"]["group_id"]) == (None, data)
    assert row["after"]["group_state"] == "one"
