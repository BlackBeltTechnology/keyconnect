"""Per-account model allow-list (gateway-runtime "Per-account model allow-list", D3).

The provider's model list is asked with the account's own token at connect time and then hourly (jittered per
account, ETag / If-None-Match where the provider sends one). Ids are prefixed with the definition's model prefix;
a dated id (`claude-sonnet-4-5-20250929`) also allows its alias (`claude-sonnet-4-5`). A provider without a list
endpoint (`models` absent: key-paste providers, Copilot, Gemini) allows every served-catalog model of its prefix.
Only a changed list writes: `accounts.models`, `kc:acct:*:models` (what the strategy enforces) and one
`/model/update` of `kc_models` (display only). A failed check keeps the last list.
"""

import hashlib
import json
import logging
import re
import uuid
from datetime import timedelta
from typing import Any

import httpx
from keyconnect_plugin import basehost
from sqlalchemy import or_, select

from ..catalog import served
from ..db.models import Account, AccountCredential
from ..litellm_admin.client import LiteLLMError
from . import definitions, deployments, oauth, store
from .definitions import Definition
from .service import Deps

log = logging.getLogger(__name__)
EVERY_S = 3600
JITTER_S = 600
_DATED = re.compile(r"-\d{8}$")


def parse(fmt: str, prefix: str, body: dict[str, Any]) -> list[str]:
    if fmt == "google":
        raw = [str(m.get("name", "")).removeprefix("models/") for m in body.get("models") or [] if isinstance(m, dict)]
    else:
        raw = [str(m.get("id", "")) for m in body.get("data") or [] if isinstance(m, dict)]
    ids = {i for i in raw if i} | {_DATED.sub("", i) for i in raw if i}
    return sorted(f"{prefix}/{i}" for i in ids)


def _by_prefix() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for k, v in served._map.items():  # read-only view of the live map (no public iterator in catalog.served)
        if not isinstance(v, dict) or v.get("mode") not in (None, "chat", "responses"):
            continue
        if "/" in k:
            out.setdefault(k.split("/", 1)[0], set()).add(k)
        elif p := v.get("litellm_provider"):
            out.setdefault(str(p), set()).add(f"{p}/{k}")
    return out


def catalog(prefix: str) -> list[str]:
    """Every served-catalog model of this provider prefix (LiteLLM keys are mostly bare ids)."""
    return sorted(_by_prefix().get(prefix, ()))


def priced_prefixes() -> set[str]:
    """Prefixes with at least one chat model whose price the served catalog knows ($0 is a price)."""
    return {
        p
        for p, ids in _by_prefix().items()
        if any(isinstance((served.lookup(i) or {}).get("input_cost_per_token"), int | float) for i in ids)
    }


def catalog_counts() -> dict[str, int]:
    """Served-catalog chat models per prefix (the Connect sheet's model count), one pass over the map."""
    return {p: len(ids) for p, ids in _by_prefix().items()}


MAX_LIST_BYTES = 2_000_000


class NotAModelApi(oauth.ProviderError):
    """The entered address answers, but has no OpenAI-style model list (404, a web page)."""

    def __init__(self, detail: str, status: int | None = None):
        super().__init__("retry", detail, status)


async def from_base(deps: Deps, d: Definition, token: str, base: str) -> list[str]:
    """`<entered api_base>/models` (OpenAI style) under the base-URL policy; no redirects, 10 s, 2 MB."""
    if why := await basehost.check(base, deps.base_hosts(), deps.resolver):
        raise oauth.ProviderError("retry", f"base refused: {why}")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with (
            httpx.AsyncClient(transport=deps.base_transport, follow_redirects=False, timeout=10) as c,
            c.stream("GET", base.rstrip("/") + "/models", headers=headers) as r,
        ):
            if r.status_code in (404, 405):
                raise NotAModelApi(f"models {r.status_code}", r.status_code)
            if r.status_code >= 400:
                raise oauth.ProviderError("retry", f"models {r.status_code}", r.status_code)
            body = b""
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > MAX_LIST_BYTES:
                    raise oauth.ProviderError("retry", "answer too large")
        data = json.loads(body)
    except httpx.HTTPError as e:
        raise oauth.ProviderError("retry", type(e).__name__) from e
    except ValueError as e:
        raise NotAModelApi("no JSON") from e
    if not isinstance(data, dict) or "data" not in data:
        raise NotAModelApi("no model list")
    ids = parse("data", d.deployment.model_prefix, data)
    if not ids:
        raise oauth.ProviderError("retry", "model list without models")
    return ids


async def answers(deps: Deps, base: str) -> bool:
    """Something answers at the entered address: any HTTP status, a slow one and a failed TLS handshake count."""
    if await basehost.check(base, deps.base_hosts(), deps.resolver):
        return False
    try:
        async with (
            httpx.AsyncClient(transport=deps.base_transport, follow_redirects=False, timeout=10) as c,
            c.stream("GET", base),
        ):
            return True
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        return "SSL" in str(e)
    except httpx.HTTPError:
        return True


async def fetch(
    deps: Deps,
    d: Definition,
    token: str,
    etag: str | None,
    endpoint: str | None = None,
    base: str | None = None,
) -> tuple[list[str] | None, str | None]:
    """`(None, etag)` = unchanged. Raises `oauth.ProviderError` on failure. A SageMaker account serves its one
    endpoint; a generated provider serves its catalog models and asks its `/models` (or the entered endpoint's)
    only when it has none."""
    if endpoint:
        return [f"{d.deployment.model_prefix}/{endpoint}"], None
    if d.generated and (cat := catalog(d.deployment.model_prefix)):
        return cat, None
    if d.models_from_base and base:
        return await from_base(deps, d, token, base), None
    if d.models is None:
        return catalog(d.deployment.model_prefix), None
    body, new_etag = await deps.provider.models(d, token, etag)
    if body is None:
        return None, etag
    ids = parse(d.models.format, d.deployment.model_prefix, body)
    if not ids:
        raise oauth.ProviderError("retry", "model list without models")
    return ids, new_etag


async def initial(
    deps: Deps, d: Definition, token: str, endpoint: str | None = None, base: str | None = None
) -> tuple[list[str], str | None]:
    """At connect: the provider's list, else the catalog's models of the prefix until the hourly check. An entered
    address that is no model API or refuses the key raises: with no model there is nothing `keycheck` could call."""
    try:
        ids, etag = await fetch(deps, d, token, None, endpoint, base)
    except NotAModelApi:
        raise
    except oauth.ProviderError as e:
        if d.models_from_base and base and e.status in (401, 403):
            raise
        log.info("model list of new %s account failed: %s", d.id, e)
        return catalog(d.deployment.model_prefix), None
    return ids or [], etag


def _token(secret: dict[str, Any]) -> str:
    return str(secret.get("access") or secret.get("api_key") or "")


async def check(deps: Deps, account_id: uuid.UUID) -> bool:
    """One hourly check; True when the allow-list changed."""
    now = deps.now_dt()
    async with deps.sessions() as s:
        a = await s.get(Account, account_id)
        cred = await s.get(AccountCredential, account_id)
        d = await definitions.active(s, a.provider_id) if a else None
    if a is None or cred is None or d is None:
        return False
    secret = deps.ring.open_json(cred.ciphertext, cred.key_id)
    try:
        base = (secret.get("params") or {}).get("api_base")
        ids, etag = await fetch(deps, d, _token(secret), a.models_etag, secret.get("endpoint"), base)
    except oauth.ProviderError as e:
        log.info("model list of %s failed: %s", account_id, e)
        ids, etag = None, a.models_etag
    changed = ids is not None and sorted(ids) != sorted(a.models or [])
    try:
        async with deps.sessions() as s, s.begin():
            a = await store.load(s, account_id, lock=True)
            if a is None:
                return False
            a.models_checked_at, a.models_etag = now, etag
            if changed and ids is not None:
                a.models = ids
                if a.deployment_id:
                    body = deployments.state_body(a.deployment_id, {"kc_models": sorted(ids)})
                    await deployments.update(s, deps.litellm, a.deployment_id, body)
    except (LiteLLMError, httpx.HTTPError) as e:  # nothing changed; retried at the next check
        log.warning("kc_models write for %s failed: %s", account_id, e)
        async with deps.sessions() as s, s.begin():
            if (row := await s.get(Account, account_id)) is not None:
                row.models_checked_at = now
        return False
    if changed:
        await store.mirror(deps.redis, a, cred)
    return changed


def _jitter_s(account_id: uuid.UUID) -> int:
    return int(hashlib.sha256(account_id.bytes).hexdigest(), 16) % JITTER_S


async def check_due(deps: Deps) -> list[uuid.UUID]:
    """Checks every connected account whose last check is older than an hour plus its jitter."""
    now = deps.now_dt()
    async with deps.sessions() as s:
        q = select(Account.id, Account.models_checked_at).where(
            Account.status.notin_(store.GONE),
            or_(Account.models_checked_at.is_(None), Account.models_checked_at <= now - timedelta(seconds=EVERY_S)),
        )
        rows = (await s.execute(q)).all()
    due = [aid for aid, at in rows if at is None or at <= now - timedelta(seconds=EVERY_S + _jitter_s(aid))]
    for aid in due:
        await check(deps, aid)
    return due
