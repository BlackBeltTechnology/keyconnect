"""Connection settings a realm admin sets on the plugin's Models page (design D28; admin-plugin "Connection settings
per model and per route", "Extra headers are write-only and checked"; litellm-admin "Route settings written into
account deployments").

- Model settings (`settings` row `plugin.model_settings`, model id -> `timeout` / `stream_timeout` seconds) are mirrored
  to redis-kc `kc:cfg:model_settings`; the gateway's pre-call hook sets them as request values.
- Route settings (`plugin.route_settings`, provider definition id -> timeouts + extra headers) are written into every
  deployment of the route's accounts. Header values are sealed with the accounts `KeyRing` and never leave this module
  except into a deployment body: `public()` gives names only.
"""

import base64
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Setting
from .crypto import KeyRing
from .definitions import Definition

MODEL_KEY = "plugin.model_settings"
ROUTE_KEY = "plugin.route_settings"
SHORT_NAMES = "plugin.short_names"  # short name -> model id
# router_settings in ops/litellm/config.yaml (git); tests/unit check they agree
GATEWAY = {"timeout": 600, "stream_timeout": 120}
BOUNDS = {"timeout": (30, 600), "stream_timeout": (10, 600)}
MAX_HEADERS = 10
TOKEN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,64}$")
VALUE = re.compile(r"^[\x20-\x7e]{1,1024}$")
KEY_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "x-api-key", "api-key", "x-goog-api-key", "cookie", "chatgpt-account-id"}
    | {"openai-organization", "openai-project"}
)
OUR_HEADERS = frozenset(
    {"user-agent", "x-app", "anthropic-beta", "anthropic-version", "host", "content-length", "content-type"}
    | {"transfer-encoding", "connection", "te", "upgrade", "keep-alive", "accept-encoding", "forwarded"}
)
OUR_PREFIXES = ("x-forwarded-", "x-kc-", "x-keyconnect-", "x-litellm-", "litellm-")
KEY_MSG = "KeyConnect sets the key. This header can't be added."
OURS_MSG = "KeyConnect or LiteLLM sets this header."


class SettingsError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field, self.message = field, message


def headers_allowed(d: Definition) -> bool:
    """Extra headers only on pay-per-token API-key routes: subscription sign-ins send what the provider's own app
    sends (gateway-runtime "Claude requests carry no added client identity")."""
    return d.login == "api_key" and d.plan in ("metered", "prepaid")


def check_timeouts(timeout: int | None, stream_timeout: int | None, inherited_timeout: int) -> None:
    for field, v in (("timeout", timeout), ("stream_timeout", stream_timeout)):
        lo, hi = BOUNDS[field]
        if v is not None and v < lo:
            raise SettingsError(field, f"At least {lo} s.")
        if v is not None and v > hi:
            raise SettingsError(field, f"At most {hi} s.")
    whole = timeout if timeout is not None else inherited_timeout
    if stream_timeout is not None and stream_timeout > whole:
        raise SettingsError("stream_timeout", "At most the whole-answer timeout.")


def header_name_error(name: str, d: Definition) -> str | None:
    low = name.lower()
    if not TOKEN.match(name):
        return "Use letters, digits and dashes, up to 64."
    if low in KEY_HEADERS:
        return KEY_MSG
    if low in OUR_HEADERS or low.startswith(OUR_PREFIXES) or low in {h.lower() for h in d.deployment.extra_headers}:
        return OURS_MSG
    return None


def header_value_error(value: str) -> str | None:
    return None if VALUE.match(value) else "1 to 1024 visible characters, no line breaks."


async def load(session: AsyncSession, key: str) -> dict[str, dict[str, Any]]:
    row = await session.get(Setting, key, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def store(session: AsyncSession, key: str, value: dict[str, Any]) -> None:
    row = await session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = dict(value)


def timeouts(entry: dict[str, Any] | None) -> dict[str, int]:
    return {k: int(entry[k]) for k in ("timeout", "stream_timeout") if entry and entry.get(k) is not None}


def header_names(entry: dict[str, Any] | None) -> list[str]:
    return sorted((entry or {}).get("header_names") or [], key=str.lower)


def public(entry: dict[str, Any] | None) -> dict[str, Any]:
    """What the plugin API shows of a route's settings: timeouts and header names, never values."""
    return {**timeouts(entry), "headers": header_names(entry)}


def open_headers(entry: dict[str, Any] | None, ring: KeyRing) -> dict[str, str]:
    if not entry or not entry.get("headers_ct"):
        return {}
    return ring.open_json(base64.b64decode(entry["headers_ct"]), entry["key_id"])


def seal_headers(headers: dict[str, str], ring: KeyRing) -> dict[str, Any]:
    if not headers:
        return {"header_names": []}
    blob, kid = ring.seal_json(headers)
    ct = base64.b64encode(blob).decode()
    return {"header_names": sorted(headers, key=str.lower), "headers_ct": ct, "key_id": kid}


def deployment_params(d: Definition, entry: dict[str, Any] | None, ring: KeyRing | None) -> dict[str, Any]:
    """The `litellm_params` a route's settings own in each deployment: timeouts and `extra_headers` (the definition's
    headers win; a value is decrypted only when the route has headers)."""
    out: dict[str, Any] = dict(timeouts(entry))
    admin = open_headers(entry, ring) if ring is not None and header_names(entry) else {}
    headers = {**admin, **d.deployment.extra_headers}
    if headers:
        out["extra_headers"] = headers
    return out


def effective(params: dict[str, Any], field: str) -> Any:
    """A deployment's effective timeout: absent = the gateway value (so both read the same in a drift check)."""
    v = params.get(field)
    return GATEWAY[field] if v is None else v
