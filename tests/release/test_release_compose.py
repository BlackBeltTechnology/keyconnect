"""CI: the production compose stack (ops/compose.yaml + ops/compose.prod.yaml with ops/.env.example). Task 13.5.

Needs the `docker compose` CLI only (no daemon work beyond `config`).
"""

import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "ops"
LONG = {"proxy", "litellm", "keyconnect-api", "keycloak", "postgres", "redis", "redis-kc", "backup"}
ONE_SHOT = {"migrate", "model-map-init", "installers-init", "realm-sync"}
OWN_IMAGES = {"litellm", "keyconnect-api", "keycloak", "backup", "migrate", "model-map-init", "installers-init"}


def config(*overlays: str, **env: str) -> dict:
    lines = (OPS / ".env.example").read_text().splitlines()
    for k, v in env.items():
        lines = [ln for ln in lines if not ln.startswith(f"{k}=")] + [f"{k}={v}"]
    env_file = OPS / ".env.release-test"
    env_file.write_text("\n".join(lines) + "\n")
    try:
        out = subprocess.run(
            [
                "docker",
                "compose",
                "--project-directory",
                str(OPS),
                "--env-file",
                str(env_file),
                "-f",
                str(OPS / "compose.yaml"),
                "-f",
                str(OPS / "compose.prod.yaml"),
                *(a for o in overlays for a in ("-f", str(OPS / o))),
                "config",
                "--format",
                "json",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
    finally:
        env_file.unlink()
    return json.loads(out)


def test_exactly_the_twelve_services():
    services = config()["services"]
    assert set(services) == LONG | ONE_SHOT
    for name in ONE_SHOT:
        assert services[name]["restart"] == "no"
    for name in LONG:
        hc = services[name]["healthcheck"]
        assert hc["interval"] == "10s" and hc["retries"] == 3, name  # unhealthy within 30 s
    images = " ".join(s["image"] for s in services.values())
    assert not re.search(r"grafana|prometheus|loki|jaeger|otel", images)


def test_released_images_pinned_by_version():
    services = config(KEYCONNECT_VERSION="0.9.0", KEYCONNECT_REGISTRY="registry.invalid/kc")["services"]
    for name, s in services.items():
        assert "build" not in s, name
        if name in OWN_IMAGES:
            assert s["image"].startswith("registry.invalid/kc/keyconnect-") and s["image"].endswith(":0.9.0"), name
        else:
            assert "@sha256:" in s["image"], name  # third-party images by digest
    assert "/downloads/0.9.0" in " ".join(services["installers-init"]["command"])


def test_only_the_proxy_publishes_80_and_443():
    services = config()["services"]
    for name, s in services.items():
        if name != "proxy":
            assert not s.get("ports"), name
    assert {(p["target"], p["published"]) for p in services["proxy"]["ports"]} == {(80, "80"), (443, "443")}
    assert services["proxy"]["environment"]["KEYCONNECT_SCHEME"] == "https"


def test_no_fixed_domain():
    """Another domain in .env leaves no trace of the placeholder; every URL is a service name or the domain."""
    rendered = json.dumps(config(KEYCONNECT_DOMAIN="kc.operator.test")["services"])
    assert "example.com" not in rendered
    hosts = set(re.findall(r"https?://([a-z0-9.-]+)", rendered))
    allowed = LONG | ONE_SHOT | {"127.0.0.1", "kc.operator.test"}
    for host in hosts:
        assert host in allowed or host.endswith(".kc.operator.test"), host
    assert {"kc.operator.test", "gateway.kc.operator.test", "kcadmin.kc.operator.test"} <= hosts
    for f in [*OPS.glob("compose*.yaml"), OPS / "caddy/Caddyfile", *OPS.glob("*/Dockerfile")]:
        if "spike" in f.name:
            continue
        for d in re.findall(r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|dev|app|cloud)\b", f.read_text()):
            assert d.endswith("example.com"), (f.name, d)


def test_production_urls_are_https():
    s = config()["services"]
    kc = s["keycloak"]["environment"]
    assert kc["KC_HOSTNAME"] == "https://keyconnect.example.com/auth"
    assert kc["KC_HOSTNAME_ADMIN"] == "https://kcadmin.keyconnect.example.com/auth"
    assert s["litellm"]["environment"]["PROXY_BASE_URL"] == "https://gateway.keyconnect.example.com"
    assert s["keyconnect-api"]["environment"]["KEYCONNECT_HTTP_PORT"] == ""


CADDY = "caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0"


def caddy_issuers(**env: str) -> str:
    env = {"KEYCONNECT_DOMAIN": "kc.localhost", "KEYCONNECT_SCHEME": "https", "KEYCONNECT_HTTP_PORT": "443", **env}
    args = [a for k, v in env.items() for a in ("-e", f"{k}={v}")]
    mount = f"{OPS / 'caddy/Caddyfile'}:/etc/caddy/Caddyfile:ro"
    out = subprocess.run(
        ["docker", "run", "--rm", *args, "-v", mount, CADDY, "caddy", "adapt", "--config", "/etc/caddy/Caddyfile"],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    ).stdout
    return json.dumps(json.loads(out)["apps"].get("tls", {}))


def test_local_staging_overlay():
    """Local staging (13.1): the production stack on this machine under kc.localhost:8443 (loopback only; host 443
    is often taken), Caddy's internal CA via the env switch; production sets neither (443, ACME)."""
    prod = config()["services"]["proxy"]
    assert "KEYCONNECT_TLS_LOCAL_CERTS" not in prod["environment"]
    assert config()["services"]["keyconnect-api"]["environment"]["KEYCONNECT_HTTPS_PORT"] == ""  # api: 443
    s = config("compose.staging.yaml", KEYCONNECT_DOMAIN="kc.localhost", KEYCONNECT_HTTPS_PORT="8443")["services"]
    proxy = s["proxy"]
    assert proxy["environment"]["KEYCONNECT_TLS_LOCAL_CERTS"] == "local_certs"
    assert [(p["host_ip"], p["target"], p["published"]) for p in proxy["ports"]] == [("127.0.0.1", 443, "8443")]
    kc = s["keycloak"]["environment"]
    assert kc["KC_HOSTNAME"] == "https://kc.localhost:8443/auth"
    assert kc["KC_HOSTNAME_ADMIN"] == "https://kcadmin.kc.localhost:8443/auth"
    assert kc["KC_REALM_HOST"] == "kc.localhost:8443" and kc["KC_REALM_PUBLIC_URL"] == "https://kc.localhost:8443"
    litellm = s["litellm"]["environment"]
    assert litellm["PROXY_BASE_URL"] == "https://gateway.kc.localhost:8443"
    assert litellm["GENERIC_AUTHORIZATION_ENDPOINT"].startswith("https://kc.localhost:8443/auth/")
    assert s["keyconnect-api"]["environment"]["KEYCONNECT_HTTPS_PORT"] == "8443"
    assert s["litellm"]["environment"]["FORWARDED_ALLOW_IPS"] == "*"  # https redirects (staging has no port 80)
    assert '"internal"' not in caddy_issuers()  # default: automatic HTTPS (ACME)
    assert '"module": "internal"' in caddy_issuers(KEYCONNECT_TLS_LOCAL_CERTS="local_certs")


def test_litellm_admin_site_goes_straight_to_sso():
    """web-frontend "Admin link to LiteLLM": the LiteLLM UI opens Keycloak sign-in directly (no username/password
    form); emergency access with the master key stays on LiteLLM's API."""
    assert config()["services"]["litellm"]["environment"]["AUTO_REDIRECT_UI_LOGIN_TO_SSO"] == "true"
