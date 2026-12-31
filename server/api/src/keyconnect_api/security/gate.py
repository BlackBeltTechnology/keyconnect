"""Admin-host gate (`gateway.<domain>`, the only admin host): host checks, sign-in requirements, blocked paths.

The admin host has its own host-scoped session (`__Host-kc-gate`, client `kc-gate`, 8 h). Issuing one needs
`keyconnect-admin` (membership records), a second check within `KEYCONNECT_ADMIN_CHECK_DAYS` (`acr` 2 in this
sign-in, or `users.second_check_at` younger than the period; level 2 is requested with `acr_values` only when
the record is older) and a Keycloak sign-in within 12 h (`max_age`). LiteLLM's own password, master-key and
other non-SSO login routes are refused at the gate (spike 2.11).
"""

import re
from datetime import datetime
from urllib.parse import unquote

from fastapi import Request

from ..settings import Settings

GATE_ACR = "mfa"  # level 2 `acr_values`; realm `acr.loa.map` = {"pwd": 1, "mfa": 2}
LEVEL_1_ACR = "pwd"  # one check (passkey or password): while the admin's recorded second check is within the period
LOA = {"pwd": 1, "mfa": 2}
MAX_AUTH_AGE_S = 12 * 3600
DAY_S = 86400
LITELLM_LOGIN_PATHS = re.compile(
    r"^/(login|v2/login|v3/login[^/]*|fallback/login|onboarding|sso/cli|sso/debug|sso/saml)(/|$)"
)
# Admin-host write policy (change group-admins-and-admin-plugin, design D11). LiteLLM routes that write data KeyConnect
# owns (litellm-admin "One owner per thing"), plus the access groups that widen key model access, UI/SSO settings that
# change through git. Enforced here, not in an edge, so every edge (bundled Caddy, nginx,
# Traefik, a local install) gets it by calling /internal/authz. Paths from LiteLLM 1.116.0's OpenAPI document.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})  # anything else (incl. unknown verbs) counts as a write
KEYCONNECT_OWNED_WRITES = re.compile(
    r"^/(key|team|user|budget|model|scim|invitation|access_group|v1/access_group|v1/unified_access_group"
    r"|management/v1|lens"  # members, teams, apps and budgets beside KeyConnect's; recorded message content
    r"|update/(ui_settings|sso_settings|internal_user_settings|default_team_settings))(/|$)"
)
# Reads sent as POST, and the admin pause (`kc_status: paused` through /model/update, litellm-admin "Admin disables an
# account"); reconcile still puts back any other deployment field.
# LiteLLM's admin UI reads this before anything else, without cookies and refusing redirects: a sign-in answer leaves
# the page dead. LiteLLM serves it to anyone: addresses and on/off flags, no version, no data. Exactly this, GET only.
OPEN_READ = "/litellm/.well-known/litellm-ui-config"
WRITE_EXCEPTIONS = re.compile(r"^/(key/health|budget/info|model/update|model/[^/]+/update)$")


def admin_host(s: Settings, raw_host: str | None) -> str | None:
    """The admin host name (no port) when `raw_host` is one of the two admin hosts, else None."""
    host = (raw_host or "").split(",")[0].strip().lower().rsplit(":", 1)[0] if raw_host else ""
    return host if host in s.admin_hosts else None


def admin_origin(s: Settings, host: str) -> str:
    return s.origin_for(host)


def second_factor(acr: object) -> bool:
    """`acr` proves a second factor: level 2 or more (`mfa`, `2`, `3`)."""
    a = str(acr or "")
    level = LOA.get(a, int(a) if a.isdigit() else 0)
    return level >= 2


def check_period_s(s: Settings) -> int:
    """`KEYCONNECT_ADMIN_CHECK_DAYS` (default 30) held to 1..90 days, in seconds."""
    return max(1, min(90, int(s.admin_check_days))) * DAY_S


def within_period(s: Settings, record: datetime | None, now: float) -> bool:
    """The admin's recorded second check (`users.second_check_at`) is younger than the period at `now`."""
    return record is not None and now - record.timestamp() < check_period_s(s)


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


def _resolved_path(path: str) -> str:
    """`_normal_path` with `.` and `..` segments resolved the way an upstream router does (`/ui/../key/x` is
    `/key/x`), so a write cannot hide behind dot segments when the edge in front does not refuse them."""
    out: list[str] = []
    for seg in _normal_path(path).split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if out:
                out.pop()
            continue
        out.append(seg)
    return "/" + "/".join(out)


def blocked_path(host: str, s: Settings, path: str) -> bool:
    """LiteLLM login routes other than its Keycloak SSO are refused on the gateway host."""
    return host == s.admin_hosts[0] and bool(LITELLM_LOGIN_PATHS.match(_normal_path(path)))


def refused_write(host: str, s: Settings, method: str, path: str) -> bool:
    """A LiteLLM admin-site write KeyConnect refuses (design D11): writes to KeyConnect-owned data."""
    if host != s.admin_hosts[0]:
        return False
    if method.upper() in SAFE_METHODS:
        return False
    p = _resolved_path(path)
    return bool(KEYCONNECT_OWNED_WRITES.match(p)) and not WRITE_EXCEPTIONS.match(p)
