"""CI: the production setup (the single-host example, docs/deploy/examples) as deploy.sh resolves it. Task 13.5;
modular-server-deployment 10.4 (the shipped compose stack is gone, the examples are what operators deploy).

Each module's resolved compose config comes from `deploy.sh export` (runs the modules' export hooks: `docker
compose config`, no daemon work). The local staging setup is the `staging` example.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "docs/deploy/examples"
LONG = {"proxy", "litellm", "keyconnect-api", "keycloak", "postgres", "redis", "redis-kc", "backup"}
ONE_SHOT = {"migrate", "model-map-init", "installers-init", "realm-cleanup", "realm-sync"}
OWN_IMAGES = {
    "litellm",
    "keyconnect-api",
    "keycloak",
    "backup",
    "migrate",
    "model-map-init",
    "installers-init",
    "realm-cleanup",
}


def python() -> str:
    found = shutil.which("python3.13") or shutil.which("python3.12") or shutil.which("python3.11")
    return (
        found
        or subprocess.run(["uv", "python", "find", ">=3.11"], capture_output=True, text=True, check=True).stdout.strip()
    )


def config(tmp: Path, example: str = "single-host", **env: str) -> dict:
    """{service: resolved compose service} of an example with its .env template filled (CHANGE-ME -> x)."""
    shutil.copytree(EXAMPLES / example, tmp / example, symlinks=False)
    shutil.copytree(EXAMPLES / "_shared", tmp / "_shared", symlinks=False)
    template = (tmp / example / ".env.example").read_text()
    (tmp / example / ".env").write_text(re.sub(r"CHANGE-ME\S*", "x", template))
    out = tmp / "export"
    r = subprocess.run(
        [str(ROOT / "ops/deploy.sh"), "export", str(tmp / example / "setup.toml"), str(out)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "KEYCONNECT_PYTHON": python(), **env},
        timeout=300,
    )
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    services: dict = {}
    for f in sorted(out.glob("*.json")):
        services |= json.loads(f.read_text())["services"]
    return services


@pytest.fixture(scope="module")
def prod(tmp_path_factory) -> dict:
    return config(tmp_path_factory.mktemp("prod"))


def test_exactly_the_twelve_services(prod):
    assert set(prod) == LONG | ONE_SHOT
    for name in LONG:
        hc = prod[name]["healthcheck"]
        assert hc["interval"] == "10s" and hc["retries"] == 3, name  # unhealthy within 30 s
        assert prod[name]["restart"] == "unless-stopped", name
    for name in ONE_SHOT:
        assert prod[name].get("restart", "no") == "no", name
    images = " ".join(s["image"] for s in prod.values())
    assert not re.search(r"grafana|prometheus|loki|jaeger|otel", images)


def test_released_images_pinned_by_version(tmp_path):
    services = config(tmp_path, KEYCONNECT_VERSION="0.9.0", KEYCONNECT_REGISTRY="registry.invalid/kc")
    for name, s in services.items():
        assert "build" not in s, name
        if name in OWN_IMAGES:
            assert s["image"].startswith("registry.invalid/kc/keyconnect-") and s["image"].endswith(":0.9.0"), name
        else:
            assert "@sha256:" in s["image"], name  # third-party images by digest
    assert "/downloads/0.9.0" in " ".join(services["installers-init"]["command"])


def test_only_the_proxy_publishes_80_and_443(prod):
    for name, s in prod.items():
        if name != "proxy":
            assert not s.get("ports"), name
    assert {(p["target"], p["published"]) for p in prod["proxy"]["ports"]} == {(80, "80"), (443, "443")}
    assert prod["proxy"]["environment"]["KC_SITE_MAIN"].startswith("https://")


def test_no_fixed_domain(tmp_path):
    """Another public URL leaves no trace of the placeholder; every URL is a service name or the domain."""
    rendered = json.dumps(
        config(
            tmp_path,
            KEYCONNECT_PUBLIC_URL="https://kc.operator.test",
            KEYCLOAK_SMTP_HOST="smtp.kc.operator.test",
            KEYCLOAK_SMTP_FROM="keyconnect@kc.operator.test",
            KEYCONNECT_FIRST_ADMIN_EMAIL="admin@kc.operator.test",
        )
    )
    assert "example.com" not in rendered
    hosts = set(re.findall(r"https?://([a-z0-9.-]+)", rendered))
    allowed = LONG | ONE_SHOT | {"127.0.0.1", "kc.operator.test"}
    for host in hosts:
        assert host in allowed or host.endswith(".kc.operator.test"), host
    assert {"kc.operator.test", "gateway.kc.operator.test"} <= hosts
    assert "kcadmin.kc.operator.test" not in hosts  # two hosts (keyconnect-owns-membership 3.4)
    for f in [
        *(EXAMPLES / "_shared").rglob("*.yaml"),
        *(EXAMPLES / "_shared").rglob("*.caddy"),
        *ROOT.glob("ops/*/Dockerfile"),
    ]:
        for d in re.findall(r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|dev|app|cloud)\b", f.read_text()):
            assert d.endswith("example.com"), (f.name, d)


def test_production_urls_are_https(prod):
    kc = prod["keycloak"]["environment"]
    assert kc["KC_HOSTNAME"] == "https://keyconnect.example.com/auth"
    assert "KC_HOSTNAME_ADMIN" not in kc  # the Keycloak console is internal only (break-glass)
    assert prod["litellm"]["environment"]["PROXY_BASE_URL"] == "https://gateway.keyconnect.example.com"
    assert prod["keyconnect-api"]["environment"]["KEYCONNECT_PUBLIC_URL"] == "https://keyconnect.example.com"


def test_local_staging_example(prod, tmp_path):
    """Local staging (13.1): the production setup on this machine under kc.localhost:8443 (loopback only; host 443
    is often taken), Caddy's internal CA; production sets neither (443, ACME)."""
    assert prod["proxy"]["environment"]["KC_CADDY_TLS"] == ""
    s = config(tmp_path, "staging")
    proxy = s["proxy"]
    assert proxy["environment"]["KC_CADDY_TLS"] == "local_certs"
    assert {(p["host_ip"], p["target"], p["published"]) for p in proxy["ports"]} == {("127.0.0.1", 443, "8443")}
    kc = s["keycloak"]["environment"]
    assert kc["KC_HOSTNAME"] == "https://kc.localhost:8443/auth"
    assert "KC_HOSTNAME_ADMIN" not in kc
    assert kc["KC_REALM_HOST"] == "kc.localhost:8443" and kc["KC_REALM_PUBLIC_URL"] == "https://kc.localhost:8443"
    litellm = s["litellm"]["environment"]
    assert litellm["PROXY_BASE_URL"] == "https://gateway.kc.localhost:8443"
    assert litellm["GENERIC_AUTHORIZATION_ENDPOINT"].startswith("https://kc.localhost:8443/auth/")
    assert s["keyconnect-api"]["environment"]["KEYCONNECT_PUBLIC_URL"] == "https://kc.localhost:8443"
    assert litellm["FORWARDED_ALLOW_IPS"] == "*"  # https redirects (staging and own-certs have no port 80)


def test_litellm_admin_site_goes_straight_to_sso(prod):
    """web-frontend "Admin link to LiteLLM": the LiteLLM UI opens Keycloak sign-in directly (no username/password
    form); emergency access with the master key stays on LiteLLM's API."""
    assert prod["litellm"]["environment"]["AUTO_REDIRECT_UI_LOGIN_TO_SSO"] == "true"


def test_no_test_switch_in_any_deployed_example():
    """Test-only switches (KEYCONNECT_TEST_*) are set only by the `test` example, never by what operators deploy."""
    for f in EXAMPLES.rglob("*"):
        if f.is_file() and "/test/" not in f.as_posix() and f.suffix in (".yaml", ".toml", ".caddy", ".example", ""):
            assert "KEYCONNECT_TEST_" not in f.read_text(errors="replace"), f
