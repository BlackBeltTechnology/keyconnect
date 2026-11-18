import pathlib

import pytest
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
    assert s.https_origin("gateway.kc.localhost") == "https://gateway.kc.localhost:8443"
    assert load({"KEYCONNECT_HTTPS_PORT": "443"}).origin == "https://keyconnect.example.com"
    # admin-host gate redirects (security/gate.py) follow the same port
    assert gate.admin_origin(s, "kcadmin.kc.localhost") == "https://kcadmin.kc.localhost:8443"
    assert gate.admin_origin(load({}), "gateway.keyconnect.example.com") == "https://gateway.keyconnect.example.com"


def test_defaults_and_overrides():
    s = load({"KEYCONNECT_RATELIMIT_API_PER_MIN": "60"})
    assert s.redis_url == "redis://redis-kc:6379/0"
    assert s.litellm_url == "http://litellm:4000"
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
