# ruff: noqa: F811  (fixtures imported from other modules are shadowed by parameters)
"""L2 (WP-kpi): keyconnect-api's read-only role on LiteLLM's database and the daily cost cross-check.

Tasks 9.7 (the role cannot read the verification-token table or write spend logs) and 9.48 (LiteLLM database
unreachable: KPIs still 200 from `request_events` and the ledger, cross-check reported as skipped). Code that
must run as keyconnect-api (its settings, its role) runs inside the container via `in_api`.
"""

import json
import subprocess

from kcstack import COMPOSE, ROOT
from test_kpi_scenarios import psql
from test_web_session import make_user, signed_in  # noqa: F401 (fixture)


def in_api(script: str, timeout: float = 300) -> dict:
    """Run a Python script inside keyconnect-api; its last stdout line is JSON."""
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-"],
        input=script,
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=timeout,
        check=False,
    )
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


ROLE_PROBE = """
import asyncio, json
import asyncpg
from keyconnect_api import settings

async def main():
    conn = await asyncpg.connect(settings.load().litellm_spend_database_url, timeout=10)
    out = {"user": await conn.fetchval("select current_user")}
    probes = {
        "select_spend": 'select count(*) from "LiteLLM_SpendLogs"',
        "select_token": 'select count(*) from "LiteLLM_VerificationToken"',
        "update_spend": 'update "LiteLLM_SpendLogs" set spend = 0',
        "insert_spend": 'insert into "LiteLLM_SpendLogs" (request_id) values (\\'kc-probe\\')',
    }
    for name, q in probes.items():
        try:
            await conn.execute(q)
            out[name] = "ok"
        except asyncpg.InsufficientPrivilegeError:
            out[name] = "permission denied"
    await conn.close()
    print(json.dumps(out))

asyncio.run(main())
"""

CROSS_CHECK = """
import asyncio, json, time
from keyconnect_api import settings
from keyconnect_api.identity import store
from keyconnect_api.kpi import crosscheck

url = settings.load().litellm_spend_database_url
print(json.dumps(asyncio.run(crosscheck.run_once(store.sessions(), time.time(), url))))
"""


def kpi(b, tab: str, **params: str) -> dict:
    r = b.get(f"/api/web/kpi/{tab}", params=params)
    assert r.status_code == 200, (tab, r.status_code, r.text[:300])
    return r.json()


def test_read_only_role_cannot_read_tokens_or_write_spend_logs():
    """E339: keyconnect-api's role on the LiteLLM DB: SELECT on the verification-token table and UPDATE (and
    INSERT) on the spend log table are rejected with a permission error; reading spend logs works."""
    out = in_api(ROLE_PROBE)
    assert out == {
        "user": "litellm_spend_ro",
        "select_spend": "ok",
        "select_token": "permission denied",
        "update_spend": "permission denied",
        "insert_spend": "permission denied",
    }


def test_litellm_db_unreachable_kpis_still_served_cross_check_skipped(make_user):
    """X310: LiteLLM database unreachable -> Overview, Cost, Accounts 200 from request_events and the ledger; the
    cost cross-check is reported as skipped (and logged). Unreachable = the litellm database refuses connections
    for the duration of the check (LiteLLM itself is not called by the KPI API)."""
    b = signed_in(make_user(is_admin=True))
    psql("delete from settings where key = 'kpi.cost_cross_check'", "keyconnect")
    psql("alter database litellm with allow_connections false", "postgres")
    try:
        psql("select pg_terminate_backend(pid) from pg_stat_activity where datname = 'litellm'", "postgres")
        skipped = in_api(CROSS_CHECK)
        for tab in ("overview", "cost", "accounts"):
            kpi(b, tab, scope="all", range="24h")
        reported = kpi(b, "cost", scope="all", range="24h")["cost_cross_check"]
    finally:
        psql("alter database litellm with allow_connections true", "postgres")
    assert skipped["status"] == "skipped" and "unreachable" in skipped["reason"]
    assert reported == skipped
    # reachable again: the next check reads LiteLLM's spend logs through the read-only role
    again = in_api(CROSS_CHECK)
    assert again["status"] in ("ok", "mismatch") and isinstance(again["litellm_usd"], float)
