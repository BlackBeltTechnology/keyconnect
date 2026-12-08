"""Schema contract: models import, every spec'd table exists, URL helpers, migrate job wiring."""

from keyconnect_api import jobs
from keyconnect_api.db import async_url, models, sync_url

REQUIRED_TABLES = {
    # identity / sync
    "groups",
    "users",
    "memberships",
    "group_sharing_rules",
    "api_keys",
    "litellm_write_log",
    # accounts
    "provider_definitions",
    "accounts",
    "account_credentials",
    "pending_refresh",
    "pending_logins",
    "quota_snapshots",
    # sharing
    "asks",
    "gifts",
    "queue_items",
    "app_events",
    # gateway / catalog
    "cooldowns",
    "catalog_versions",
    "served_maps",
    "catalog_events",
    # kpi
    "request_events",
    "model_insight",
    "model_insight_map",
    # websec
    "web_sessions",
    "devices",
    "gate_access_log",
    "audit_events",
    "operator_alerts",
    # release
    "settings",
}


def test_every_required_table_is_modelled():
    assert REQUIRED_TABLES <= set(models.Base.metadata.tables)


def test_secrets_are_only_stored_as_blobs_or_hashes():
    cred = models.Base.metadata.tables["account_credentials"].c
    assert {"ciphertext", "key_id"} <= set(cred.keys())
    key_cols = set(models.Base.metadata.tables["api_keys"].c.keys())
    assert "token_hash" in key_cols and not {"key", "secret", "api_key"} & key_cols


def test_url_drivers():
    url = "postgresql://keyconnect:pw@postgres:5432/keyconnect"
    assert sync_url(url) == "postgresql+psycopg://keyconnect:pw@postgres:5432/keyconnect"
    assert async_url(url) == "postgresql+asyncpg://keyconnect:pw@postgres:5432/keyconnect"
    assert sync_url("postgresql+psycopg://x/y") == "postgresql+psycopg://x/y"


def test_migrate_job_runs_alembic_upgrade(monkeypatch):
    seen = {}
    monkeypatch.setenv("KEYCONNECT_DATABASE_URL", "postgresql://u:p@h/db")
    monkeypatch.setattr(jobs, "upgrade_head", lambda url: seen.setdefault("url", url))
    assert jobs.main(["migrate"]) == 0
    assert seen["url"] == "postgresql://u:p@h/db"


def test_migrate_job_needs_database_url(monkeypatch, capsys):
    monkeypatch.delenv("KEYCONNECT_DATABASE_URL", raising=False)
    assert jobs.main(["migrate"]) == 1
    assert "KEYCONNECT_DATABASE_URL" in capsys.readouterr().err


# ---- modular-server-deployment 2.7: the operator's postgresql:// URL passes through whole (TLS parameters)


async def _select_one(url: str) -> int:
    import sqlalchemy as sa
    from keyconnect_api.db import async_engine

    engine = async_engine(url)
    try:
        async with engine.connect() as c:
            return (await c.execute(sa.text("select 1"))).scalar_one()
    finally:
        await engine.dispose()


async def test_async_engine_takes_libpq_tls_parameters(pg_url):
    sep = "&" if "?" in pg_url else "?"
    assert await _select_one(f"{pg_url}{sep}sslmode=prefer") == 1  # test Postgres has no TLS: prefer falls back
    assert await _select_one(f"{pg_url}{sep}sslmode=disable&application_name=kc") == 1


async def test_tls_required_but_not_offered_names_tls(pg_url):
    import pytest

    sep = "&" if "?" in pg_url else "?"
    with pytest.raises(Exception) as e:
        await _select_one(f"{pg_url}{sep}sslmode=require")
    assert not isinstance(e.value, TypeError)
    assert "ssl" in str(e.value).lower() or "SSL" in type(e.value).__name__
