"""L2 stack isolation: separate databases and roles (13.16), redis-kc never evicts the ledger (13.17)."""

import subprocess

import pytest
import redis
from kcstack import COMPOSE, REDIS_KC_PORT


def psql(user: str, password: str, db: str, query: str) -> subprocess.CompletedProcess[str]:
    cmd = [
        *COMPOSE,
        "exec",
        "-T",
        "-e",
        f"PGPASSWORD={password}",
        "postgres",
        "psql",
        "-h",
        "127.0.0.1",
        "-U",
        user,
        "-d",
        db,
        "-tAc",
        query,
    ]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def test_database_isolation(stack):
    """E496 (13.16): keyconnect-api's role on LiteLLM's database reads only the spend logs."""
    ro = stack.get("PG_PASSWORD_LITELLM_SPEND_RO")
    if not ro:
        pytest.skip("no PG_PASSWORD_LITELLM_SPEND_RO in ops/.env")
    ok = psql("litellm_spend_ro", ro, "litellm", 'select count(*) from "LiteLLM_SpendLogs"')
    assert ok.returncode == 0, ok.stderr
    denied = [
        psql("litellm_spend_ro", ro, "litellm", 'insert into "LiteLLM_SpendLogs" ("request_id") values (\'x\')'),
        psql("litellm_spend_ro", ro, "litellm", 'select count(*) from "LiteLLM_VerificationToken"'),
        psql("litellm_spend_ro", ro, "keycloak", "select 1"),
        psql("keyconnect", stack["PG_PASSWORD_KEYCONNECT"], "keycloak", "select 1"),
        psql("keyconnect", stack["PG_PASSWORD_KEYCONNECT"], "litellm", 'select count(*) from "LiteLLM_SpendLogs"'),
    ]
    for r in denied:
        assert r.returncode != 0 and "permission denied" in r.stderr, r.stderr


def test_redis_kc_noeviction_and_aof(stack):
    """E497 (13.17): noeviction + AOF; near the memory limit extra writes fail with OOM and no kc: key is lost."""
    r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT)
    assert r.config_get("maxmemory-policy")["maxmemory-policy"] == "noeviction"
    assert r.config_get("appendonly")["appendonly"] == "yes"
    old = r.config_get("maxmemory")["maxmemory"]
    filler = [f"kc:test:fill:{i}" for i in range(400)]
    try:
        used = int(r.info("memory")["used_memory"])
        r.config_set("maxmemory", used + 2 * 1024 * 1024)
        written = 0
        with pytest.raises(redis.exceptions.OutOfMemoryError):
            for key in filler:
                r.set(key, b"x" * 16384)
                written += 1
        before = sum(1 for _ in r.scan_iter("kc:*", count=1000))
        with pytest.raises(redis.exceptions.OutOfMemoryError):
            r.set("kc:test:fill:extra", b"x" * 16384)
        assert sum(1 for _ in r.scan_iter("kc:*", count=1000)) == before
        assert written > 0
    finally:
        r.config_set("maxmemory", old)
        r.delete(*filler, "kc:test:fill:extra")
