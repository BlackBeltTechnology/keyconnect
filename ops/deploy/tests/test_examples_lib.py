"""6.2: the examples' shared hook library (docs/deploy/examples/_shared/lib). `derive.py` turns the public URL,
admin-host and TLS settings into the values the compose fragments use (printed as shell assignments)."""

import pathlib
import shlex
import subprocess
import sys

import pytest

LIB = pathlib.Path(__file__).resolve().parents[3] / "docs/deploy/examples/_shared/lib"


def derive(**env: str) -> dict[str, str]:
    out = subprocess.run(
        [sys.executable, str(LIB / "derive.py")], env=env, check=True, capture_output=True, text=True
    ).stdout
    return dict(shlex.split(line)[1].split("=", 1) for line in out.splitlines())


def test_https_production():
    d = derive(KEYCONNECT_PUBLIC_URL="https://kc.example.com")
    assert d["KC_PUBLIC_ORIGIN"] == "https://kc.example.com"
    assert d["KC_PUBLIC_HOST"] == "kc.example.com" and d["KC_PUBLIC_HOSTPORT"] == "kc.example.com"
    assert d["KC_PUBLIC_SCHEME"] == "https"
    assert d["KC_LITELLM_ADMIN_ORIGIN"] == "https://gateway.kc.example.com"
    assert not [k for k in d if "KC_ADMIN" in k]  # two hosts only (keyconnect-owns-membership 3.4)
    assert d["KC_SITE_MAIN"] == "https://kc.example.com"
    assert d["KC_SITE_LITELLM_ADMIN"] == "https://gateway.kc.example.com"
    assert d["KC_CADDY_TLS"] == "" and d["KC_CADDY_SITE_TLS"] == ""


def test_http_with_a_port_keeps_the_port_in_public_links():
    d = derive(KEYCONNECT_PUBLIC_URL="http://localhost:8490")
    assert d["KC_PUBLIC_HOSTPORT"] == "localhost:8490" and d["KC_PUBLIC_ORIGIN"] == "http://localhost:8490"
    assert d["KC_LITELLM_ADMIN_ORIGIN"] == "http://gateway.localhost:8490"
    assert d["KC_SITE_MAIN"] == "http://localhost"  # the edge listens on 80 in its container


def test_internal_ca_and_custom_admin_hosts():
    d = derive(
        KEYCONNECT_PUBLIC_URL="https://kc.localhost:8443",
        KEYCONNECT_TLS="internal",
        KEYCONNECT_LITELLM_ADMIN_HOST="llm-admin.corp",
    )
    assert d["KC_CADDY_TLS"] == "local_certs"
    assert d["KC_LITELLM_ADMIN_ORIGIN"] == "https://llm-admin.corp:8443"
    assert d["KC_SITE_LITELLM_ADMIN"] == "https://llm-admin.corp"


def test_own_certificate_files():
    d = derive(KEYCONNECT_PUBLIC_URL="https://kc.example.com", KEYCONNECT_TLS="files")
    assert d["KC_SITE_MAIN"] == "https://kc.example.com"
    assert d["KC_CADDY_SITE_TLS"] == "tls /certs/cert.pem /certs/key.pem" and d["KC_CADDY_TLS"] == ""


def test_tls_off_behind_a_front_proxy_listens_plain_http():
    d = derive(KEYCONNECT_PUBLIC_URL="https://kc.example.com", KEYCONNECT_TLS="off")
    assert d["KC_PUBLIC_ORIGIN"] == "https://kc.example.com"  # links stay https
    assert d["KC_SITE_MAIN"] == "http://kc.example.com"


@pytest.mark.parametrize("url", ["", "kc.example.com", "ftp://kc.example.com", "https://kc.example.com/path"])
def test_bad_public_url_names_the_setting(url):
    r = subprocess.run(
        [sys.executable, str(LIB / "derive.py")],
        env={"KEYCONNECT_PUBLIC_URL": url},
        check=False,
        capture_output=True,
        text=True,
    )
    assert r.returncode != 0 and "KEYCONNECT_PUBLIC_URL" in r.stderr


def status(services: str, ps: str) -> dict:
    out = subprocess.run(
        [sys.executable, str(LIB / "status.py"), services], input=ps, check=True, capture_output=True, text=True
    ).stdout
    import json

    return json.loads(out)


def test_status_healthy_running_and_unhealthy():
    ok = '{"Service":"a","State":"running","Health":"healthy"}\n{"Service":"b","State":"running","Health":""}\n'
    assert status("a b", ok)["healthy"] is True
    s = status("a b", '{"Service":"a","State":"running","Health":"starting"}\n')
    assert s["healthy"] is False and "a: starting" in s["detail"] and "b: not created" in s["detail"]
    s = status("a", '[{"Service":"a","State":"exited","Status":"Exited (1)"}]')
    assert s["healthy"] is False and "exited" in s["detail"]


def test_plugin_claim_key_is_derived_from_the_salt_key():
    """group-admins-and-admin-plugin 6.4/D8: deploy derives KC_PLUGIN_AUTH_KEY = urlsafe_b64(HMAC-SHA256(salt,
    "keyconnect")), LiteLLM's plugin claim key; keyconnect-api gets only that value."""
    import base64
    import hashlib
    import hmac

    d = derive(KEYCONNECT_PUBLIC_URL="https://kc.example.com", LITELLM_SALT_KEY="salt-1")
    want = base64.urlsafe_b64encode(hmac.new(b"salt-1", b"keyconnect", hashlib.sha256).digest()).decode()
    assert d["KC_PLUGIN_AUTH_KEY"] == want
    assert "KC_PLUGIN_AUTH_KEY" not in derive(KEYCONNECT_PUBLIC_URL="https://kc.example.com")
