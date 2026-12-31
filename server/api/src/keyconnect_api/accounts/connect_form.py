"""The API-key connect form (subscription-accounts "Every LiteLLM provider is connectable").

`check(d, values, allowed, resolver)` validates the posted fields against the definition's `form` (LiteLLM's
credential fields): unknown, missing, select, JSON and base-URL checks (`keyconnect_plugin.basehost`, admin
allowlist `connect.allowedBaseHosts`), at least one secret when no base URL is entered, the key prefix. Returns the
LiteLLM params and the SageMaker endpoint (`model`). `identity` hashes the secrets (one account per credential).
Values are never logged or echoed in errors.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from keyconnect_plugin import basehost
from keyconnect_plugin.ledger import keys

from . import oauth
from .definitions import PRICE_PARAMS, SECRET_KINDS, Definition

PRICE = re.compile(r"\d{1,6}(\.\d{1,6})?", re.A)
MAX_VALUE = 16_384  # a service-account JSON is ~2.5 KB


class FormError(ValueError):
    pass


@dataclass(frozen=True)
class Checked:
    params: dict[str, str]  # LiteLLM params (credentials, api_base, api_version, ...) and the entered prices
    endpoint: str | None  # SageMaker endpoint name: the one model of the account
    user_base: bool  # an entered endpoint (re-checked by the strategy before each request)


def allowed_base_hosts(config_file: str | Path) -> list[str]:
    """`connect.allowedBaseHosts` in the git-managed config file (missing file or key = none)."""
    try:
        data = yaml.safe_load(Path(config_file).read_text()) or {}
    except FileNotFoundError:
        return []
    hosts = (data.get("connect") or {}).get("allowedBaseHosts") or []
    return [str(h) for h in hosts if isinstance(h, str | int)]


async def mirror_base_hosts(redis: Any, config_file: str | Path) -> None:
    """For the strategy's request-time check. Without a config file here another server may have it: never written."""
    if Path(config_file).is_file():
        await redis.set(keys.cfg_base_hosts(), json.dumps(sorted(allowed_base_hosts(config_file))))


def price_problem(value: str) -> str | None:
    return None if PRICE.fullmatch(value) else "use a number such as 0.50, or 0 if it costs nothing"


async def check(d: Definition, values: dict[str, Any], allowed: list[str], resolver: basehost.Resolver) -> Checked:
    form = {f.name: f for f in d.form}
    for name in values:
        if name not in form:
            raise FormError(f"{d.name} has no field '{name[:40]}'.")
    v = {k: str(x).strip() for k, x in values.items() if x is not None and str(x).strip()}
    for k, x in v.items():
        if len(x) > MAX_VALUE:
            raise FormError(f"{form[k].label} is too long.")
    for f in form.values():
        if f.name not in v:
            if f.required:
                raise FormError(f"Enter {f.label}.")
            continue
        x = v[f.name]
        if f.kind == "select" and f.options and x not in f.options:
            raise FormError(f"Pick one of the listed values for {f.label}.")
        if f.name in PRICE_PARAMS and (why := price_problem(x)):
            raise FormError(f"{f.label}: {why}.")
        if f.kind == "json":
            try:
                ok = isinstance(json.loads(x), dict)
            except ValueError:
                ok = False
            if not ok:
                raise FormError(f"{f.label} must be the JSON file's content.")
        if f.kind == "url" and (why := await basehost.check(x, allowed, resolver)):
            raise FormError(f"{f.label} can't be used: {why}.")
    secrets = [f for f in form.values() if f.kind in SECRET_KINDS]
    if not d.needs_base_url and secrets and not any(f.name in v for f in secrets):
        raise FormError(f"Enter {secrets[0].label}.")
    key = v.get("api_key")
    # a header can't carry anything else (a zero-width space copied along)
    if key and (not key.isascii() or not key.isprintable() or not key.startswith(d.api_key_prefix or "")):
        raise FormError("This doesn't look like a key for this provider.")
    endpoint = v.pop("model", None)
    return Checked(params=v, endpoint=endpoint, user_base=any(form[k].kind == "url" for k in v))


def identity(d: Definition, c: Checked) -> str:
    """Provider account id of a pasted credential: the key alone (unchanged for one-key providers), else every
    secret and the endpoint."""
    secret_names = {f.name for f in d.form if f.kind in SECRET_KINDS}
    secrets = {k: x for k, x in c.params.items() if k in secret_names}
    if set(secrets) == {"api_key"} and not c.user_base and c.endpoint is None:
        return "key-" + oauth.state_hash(secrets["api_key"])[:32]
    body = json.dumps({**secrets, "api_base": c.params.get("api_base"), "model": c.endpoint}, sort_keys=True)
    return "key-" + oauth.state_hash(body)[:32]
