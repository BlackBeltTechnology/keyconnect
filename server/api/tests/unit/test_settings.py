import pathlib

import pytest
from keyconnect_api import settings
from keyconnect_api.security import gate
from keyconnect_api.settings import VARS, MissingSetting, load

ROOT = pathlib.Path(__file__).resolve().parents[4]


def test_domain_defaults_to_placeholder():
    s = load({})
    assert s.origin == "https://keyconnect.example.com"
    assert s.admin_hosts == ("gateway.keyconnect.example.com", "kcadmin.keyconnect.example.com")


def test_operator_domain_needs_no_rebuild():
    assert load({"KEYCONNECT_DOMAIN": "kc.acme.test"}).origin == "https://kc.acme.test"


def test_dev_port_uses_plain_http():
    assert load({"KEYCONNECT_DOMAIN": "localhost", "KEYCONNECT_HTTP_PORT": "8480"}).origin == "http://localhost:8480"


def test_public_https_port_other_than_443_is_in_every_origin():
    """Local staging on https://kc.localhost:8443; 443 (the default) keeps the bare origin."""
    s = load({"KEYCONNECT_DOMAIN": "kc.localhost", "KEYCONNECT_HTTPS_PORT": "8443"})
    assert s.origin == "https://kc.localhost:8443"
    assert s.origin_for("gateway.kc.localhost") == "https://gateway.kc.localhost:8443"
    assert load({"KEYCONNECT_HTTPS_PORT": "443"}).origin == "https://keyconnect.example.com"
    # admin-host gate redirects (security/gate.py) follow the same port
    assert gate.admin_origin(s, "kcadmin.kc.localhost") == "https://kcadmin.kc.localhost:8443"
    assert gate.admin_origin(load({}), "gateway.keyconnect.example.com") == "https://gateway.keyconnect.example.com"


def test_defaults_and_overrides():
    s = load({"KEYCONNECT_RATELIMIT_API_PER_MIN": "60"})
    assert s.redis_url == "" and s.litellm_url == ""  # addresses have no compose-name default
    assert s.keycloak_realm == "keyconnect"
    assert s.ratelimit_api_per_min == 60
    assert s.min_app_version == "0.0.0"


def test_secrets_have_no_default_and_fail_loudly_when_used():
    s = load({})
    with pytest.raises(MissingSetting, match="LITELLM_MASTER_KEY"):
        s.require("litellm_master_key")
    assert load({"LITELLM_MASTER_KEY": "k"}).require("litellm_master_key") == "k"
    for v in VARS:
        if v.secret:
            assert v.default is None, v.env


def test_secret_values_never_appear_in_repr():
    s = load({"LITELLM_MASTER_KEY": "sk-very-secret"})
    assert "sk-very-secret" not in repr(s)


def test_every_variable_is_documented():
    doc = (ROOT / "docs" / "architecture.md").read_text()
    missing = [v.env for v in VARS if f"`{v.env}`" not in doc]
    assert not missing


# ---- modular-server-deployment: no service address defaults to a compose name

ADDRESS_ENVS = {
    "KEYCONNECT_DATABASE_URL": "postgresql://kc@db.corp.internal:5432/keyconnect",
    "KEYCONNECT_REDIS_URL": "redis://cache.corp.internal:6379/0",
    "LITELLM_URL": "http://llm.corp.internal:4000",
    "LITELLM_REPLICAS_HOST": "llm.corp.internal",
    "KEYCLOAK_INTERNAL_URL": "http://sso.corp.internal:8080/auth",
}


def test_no_address_defaults_to_a_compose_name():
    s = settings.load({})
    assert settings.missing_addresses(s) == list(ADDRESS_ENVS)
    for name in ("postgres", "redis-kc", "litellm", "keycloak"):
        assert all(name not in str(getattr(s, a) or "") for a in settings.ADDRESS_SETTINGS)


def test_external_addresses_are_used_as_given():
    s = settings.load(ADDRESS_ENVS)
    assert settings.missing_addresses(s) == []
    assert (s.database_url, s.litellm_url) == (ADDRESS_ENVS["KEYCONNECT_DATABASE_URL"], ADDRESS_ENVS["LITELLM_URL"])


async def test_start_fails_naming_a_missing_address(monkeypatch):
    from fastapi import FastAPI
    from keyconnect_api import services

    for k, v in ADDRESS_ENVS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("LITELLM_URL")
    with pytest.raises(settings.MissingSetting, match="LITELLM_URL"):
        async with services.lifespan(FastAPI()):
            pass


# ---- modular-server-deployment: public URL and admin hostnames are settings


def test_public_url_drives_every_public_origin():
    s = load({"KEYCONNECT_PUBLIC_URL": "https://kc.example.com/", "KEYCONNECT_DOMAIN": "ignored.example"})
    assert s.origin == "https://kc.example.com"
    assert s.main_host == "kc.example.com"
    assert s.admin_hosts == ("gateway.kc.example.com", "kcadmin.kc.example.com")
    assert gate.admin_origin(s, "gateway.kc.example.com") == "https://gateway.kc.example.com"


def test_public_url_port_reaches_admin_origins():
    s = load({"KEYCONNECT_PUBLIC_URL": "https://kc.localhost:8443"})
    assert s.origin == "https://kc.localhost:8443"
    assert gate.admin_origin(s, "kcadmin.kc.localhost") == "https://kcadmin.kc.localhost:8443"


def test_custom_admin_hostnames():
    s = load(
        {
            "KEYCONNECT_PUBLIC_URL": "https://kc.example.com",
            "KEYCONNECT_LITELLM_ADMIN_HOST": "llm-admin.corp.example",
            "KEYCONNECT_KC_ADMIN_HOST": "sso-admin.corp.example",
        }
    )
    assert s.admin_hosts == ("llm-admin.corp.example", "sso-admin.corp.example")
    assert gate.admin_host(s, "llm-admin.corp.example") == "llm-admin.corp.example"
    assert gate.admin_host(s, "gateway.kc.example.com") is None
    assert gate.admin_origin(s, "sso-admin.corp.example") == "https://sso-admin.corp.example"


def test_https_public_url_behind_plain_http_edge():
    """TLS ends at a front proxy: public links stay https whatever the edge listens on (no redirect loop)."""
    s = load({"KEYCONNECT_PUBLIC_URL": "https://kc.example.com", "KEYCONNECT_HTTP_PORT": "8480"})
    assert s.origin == "https://kc.example.com"
    assert gate.admin_origin(s, "gateway.kc.example.com") == "https://gateway.kc.example.com"
