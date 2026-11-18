"""L2: gateway-runtime rules the identity sync relies on (WP-sync extras, tasks 3.29, 3.31).

3.29: a Keycloak access token is not an API key: LiteLLM's virtual-key auth refuses it, nothing goes upstream.
3.31: keyconnect-api reads LiteLLM's database only through `litellm_spend_ro` (`ops/postgres/init-databases.sh`):
spend logs readable, the key table not, nothing writable.
"""

import json
import subprocess
import uuid

import httpx
import pytest
from kcstack import COMPOSE, LITELLM, PROXY, ROOT
from test_sharing_api import people
from test_sync_events import admin_client, full_sync, new_group


@pytest.fixture(scope="module")
def kca(stack) -> httpx.Client:
    return admin_client(stack)


def test_keycloak_access_token_is_refused_by_litellm(kca, fake, kc):
    """E132 (3.29): a valid kc-desktop access token as `Authorization: Bearer` on `POST /v1/responses` -> 401
    from LiteLLM; 0 upstream calls."""
    gid = new_group(kca, "runtime")
    full_sync()
    ana = people(kca, gid, "Ana")[0]
    marker = f"kc-token-{uuid.uuid4().hex}"
    body = {"model": kc.model, "input": marker}
    for base in (LITELLM["a"], PROXY):
        r = httpx.post(f"{base}/v1/responses", headers={"Authorization": f"Bearer {ana.token}"}, json=body, timeout=30)
        assert r.status_code == 401, (base, r.status_code, r.text)
    assert not [q for q in fake.requests() if marker in json.dumps(q.get("body"))]


def _psql(stack, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [*COMPOSE, "exec", "-T", "-e", f"PGPASSWORD={stack['PG_PASSWORD_LITELLM_SPEND_RO']}", "postgres",
         "psql", "-h", "127.0.0.1", "-U", "litellm_spend_ro", "-d", "litellm", "-v", "ON_ERROR_STOP=1", "-tAc", sql],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )  # fmt: skip


def test_api_db_role_reads_spend_logs_only(stack):
    """E134 (3.31): keyconnect-api's LiteLLM DB role: SELECT on the key table refused, SELECT on spend logs
    allowed, INSERT on spend logs refused."""
    keys = _psql(stack, 'SELECT count(*) FROM "LiteLLM_VerificationToken"')
    assert keys.returncode != 0 and "permission denied" in keys.stderr, keys
    spend = _psql(stack, 'SELECT count(*) FROM "LiteLLM_SpendLogs"')
    assert spend.returncode == 0, spend.stderr
    ins = _psql(
        stack,
        """INSERT INTO "LiteLLM_SpendLogs" (request_id, call_type, "startTime", "endTime")
                          VALUES ('kc-test', 'x', now(), now())""",
    )
    assert ins.returncode != 0 and "permission denied" in ins.stderr, ins
