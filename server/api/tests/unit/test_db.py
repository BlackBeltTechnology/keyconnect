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
