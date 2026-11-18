"""Admin-host gate (`gateway.<domain>`, `kcadmin.<domain>`): host checks, sign-in requirements, blocked paths.

Each admin host has its own host-scoped session (`__Host-kc-gate`, client `kc-gate`, 8 h). Issuing one needs
`keyconnect-admin` (membership store), a second factor (`acr` = `GATE_ACR`, requested with `acr_values`)
and a Keycloak sign-in within 12 h (`max_age`). LiteLLM's own password, master-key and other non-SSO login
routes are refused at the gate (spike 2.11).
"""

import re
from urllib.parse import unquote

from fastapi import Request

from ..settings import Settings

GATE_ACR = "mfa"  # requested `acr_values`; realm `acr.loa.map` = {"pwd": 1, "mfa": 2}
LOA = {"pwd": 1, "mfa": 2}
MAX_AUTH_AGE_S = 12 * 3600
LITELLM_LOGIN_PATHS = re.compile(
    r"^/(login|v2/login|v3/login[^/]*|fallback/login|onboarding|sso/cli|sso/debug|sso/saml)(/|$)"
)


def admin_host(s: Settings, raw_host: str | None) -> str | None:
    """The admin host name (no port) when `raw_host` is one of the two admin hosts, else None."""
    host = (raw_host or "").split(",")[0].strip().lower().rsplit(":", 1)[0] if raw_host else ""
    return host if host in s.admin_hosts else None


def admin_origin(s: Settings, host: str) -> str:
    if s.http_port:
        return f"http://{host}:{s.http_port}"
    return s.https_origin(host)


def second_factor(acr: object) -> bool:
    """`acr` proves a second factor: level 2 or more (`mfa`, `2`, `3`)."""
    a = str(acr or "")
    level = LOA.get(a, int(a) if a.isdigit() else 0)
    return level >= 2


def request_admin_host(s: Settings, request: Request) -> str | None:
    return admin_host(s, request.headers.get("host"))


def _normal_path(path: str) -> str:
    """The path as an upstream may read it: query dropped, percent-decoded until stable, `//` collapsed,
    lower case (Starlette decodes `%6cogin` to `/login`)."""
    p = path.split("?", 1)[0]
    for _ in range(5):
        q = unquote(p)
        if q == p:
            break
        p = q
    return re.sub(r"/{2,}", "/", p).lower()


def blocked_path(host: str, s: Settings, path: str) -> bool:
    """LiteLLM login routes other than its Keycloak SSO are refused on the gateway host."""
    return host == s.admin_hosts[0] and bool(LITELLM_LOGIN_PATHS.match(_normal_path(path)))
