"""Plugin Models page API (design D28; admin-plugin "Models page", "Models page holds hundreds of models", "Model drawer
shows LiteLLM's model data", "Connection settings per model and per route", "Extra headers are write-only and checked").

- `GET /models`: makers, routes (provider definitions with accounts), models with LiteLLM's data from the served map,
  short names, model and route settings. Header values are never in an answer: names only.
- `PUT|DELETE /short-names/{name}`, `/model-settings/{id}`, `/route-settings/{provider}`: audited (source "LiteLLM
  plugin", names only), model settings and short names mirrored to redis-kc; route settings go into every account
  deployment of the route (`accounts.route_settings`).
"""

import json
import re
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter
from keyconnect_plugin.ledger import keys as ledger_keys
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ... import audit
from ...accounts import definitions, route_settings
from ...accounts import deployments as acc_dep
from ...accounts.crypto import KeyRing
from ...catalog import served
from ...db.models import Account, CatalogVersion, Group, Setting
from ...errors import Code, KeyConnectError, unavailable
from ...identity import membership
from ...identity import service as identity_service
from ...litellm_admin.client import LiteLLMError
from ...plugin import auth as pauth
from ...security import runtime
from ..common import StrictBody
from .groups import SOURCE

router = APIRouter()
SHORT_NAMES = route_settings.SHORT_NAMES
LIVE = ("active", "refresh_failing")
MAKERS = {
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "gemini": "Google",
    "vertex_ai": "Google",
    "mistral": "Mistral",
    "deepseek": "DeepSeek",
    "zai": "Z.ai",
    "xai": "xAI",
}
CAPS = {
    "vision": "supports_vision",
    "tools": "supports_function_calling",
    "reasoning": "supports_reasoning",
    "prompt_caching": "supports_prompt_caching",
    "pdf": "supports_pdf_input",
}
DATED = re.compile(r"^(.+)-(\d{8}|\d{4}-\d{2}-\d{2})$")


def _ring() -> KeyRing:
    from ...accounts import service as accounts_service

    return accounts_service.get().ring


def _bad(message: str, field: str | None = None) -> KeyConnectError:
    return KeyConnectError(400, Code.BAD_REQUEST, message, extra={"field": field} if field else None)


class Clear(StrictBody):
    was: dict[str, Any] | None = None


def _check_unchanged(was: dict[str, Any] | None, now: dict[str, Any]) -> None:
    """`was`: the settings the caller edited, as `GET /models` gave them. A save in between is not overwritten (the
    same answer as the sharing rules' compare token)."""
    if was is not None and was != now:
        raise KeyConnectError(409, Code.CONFLICT, membership.CHANGED)


def _maker_name(maker: str) -> str:
    return MAKERS.get(maker) or maker.replace("_", " ").title()


# ---------------------------------------------------------------- stored settings
async def _short_names(session: AsyncSession) -> dict[str, str]:
    row = await session.get(Setting, SHORT_NAMES, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _live_accounts(session: AsyncSession) -> list[Account]:
    q = select(Account).where(Account.status.in_(LIVE), ~Account.admin_disabled)
    return list((await session.execute(q)).scalars())


async def _served(session: AsyncSession) -> dict[str, set[str]]:
    """Model id -> groups that can use it (a group can use a model when one of its active accounts serves it)."""
    out: dict[str, set[str]] = {}
    for a in await _live_accounts(session):
        for m in a.models or []:
            out.setdefault(m, set()).add(a.group_id or "*")
    return out


async def _mirror(key: str, value: dict[str, Any]) -> None:
    await identity_service.get().redis.set(key, json.dumps(value, sort_keys=True))


# ---------------------------------------------------------------- the page
def _per_million(entry: dict[str, Any], field: str) -> float | None:
    v = entry.get(field)
    return round(float(v) * 1_000_000, 6) if isinstance(v, int | float) else None


def _host(d: definitions.Definition) -> str | None:
    return urlparse(d.deployment.api_base).hostname if d.deployment.api_base else None


@router.get("/models")
async def models_page(who: pauth.Admin) -> dict:
    async with runtime.get().db() as session:
        accounts = await _live_accounts(session)
        gnames = dict((await session.execute(select(Group.id, Group.name).where(Group.deleted_at.is_(None)))).all())
        short = await _short_names(session)
        model_set = await route_settings.load(session, route_settings.MODEL_KEY)
        route_set = await route_settings.load(session, route_settings.ROUTE_KEY)
        defs = {p: await definitions.active(session, p) for p in sorted({a.provider_id for a in accounts})}
        cat = (
            await session.execute(
                select(CatalogVersion.source, CatalogVersion.fetched_at)
                .where(CatalogVersion.accepted.is_(True))
                .order_by(CatalogVersion.fetched_at.desc())
                .limit(1)
            )
        ).first()
    by_model: dict[str, list[Account]] = {}
    for a in accounts:
        for m in a.models or []:
            by_model.setdefault(m, []).append(a)
    ids = set(by_model)

    def group_list(accs: list[Account]) -> list[dict[str, str]]:
        gids = {a.group_id or "*" for a in accs}
        if "*" in gids:
            return [{"id": "*", "name": "All groups"}]
        return [{"id": g, "name": gnames[g]} for g in sorted(gids, key=lambda g: gnames.get(g, "")) if g in gnames]

    short_on: dict[str, list[str]] = {}
    for name, target in sorted(short.items()):
        short_on.setdefault(target, []).append(name)
    rows = []
    makers: dict[str, str] = {}
    for mid in sorted(ids):
        entry = served.lookup(mid) or {}
        accs = by_model[mid]
        maker = entry.get("litellm_provider") or sorted(a.family for a in accs)[0]
        makers[maker] = _maker_name(maker)
        dated = DATED.match(mid)
        rows.append(
            {
                "id": mid,
                "maker": maker,
                "name": mid.split("/", 1)[-1],
                "base": dated.group(1) if dated and dated.group(1) in ids else None,
                "context": entry.get("max_input_tokens") or entry.get("max_tokens"),
                "max_output": entry.get("max_output_tokens"),
                "price": {
                    "in": _per_million(entry, "input_cost_per_token"),
                    "out": _per_million(entry, "output_cost_per_token"),
                    "cache": _per_million(entry, "cache_read_input_token_cost"),
                },
                "caps": {k: bool(entry.get(f)) for k, f in CAPS.items()},
                "groups": group_list(accs),
                "routes": sorted({a.provider_id for a in accs}),
                "served": {  # per route: how many accounts serve it, for which groups
                    pid: {"accounts": len(ra), "groups": [g["name"] for g in group_list(ra)]}
                    for pid in sorted({a.provider_id for a in accs})
                    for ra in [[a for a in accs if a.provider_id == pid]]
                },
                "short": short_on.get(mid, []),
            }
        )
    routes: dict[str, Any] = {}
    for pid, d in defs.items():
        if d is None:
            continue
        accs = [a for a in accounts if a.provider_id == pid]
        routes[pid] = {
            "name": d.name,
            "kind": "api" if d.login == "api_key" else "subscription",
            "headers_allowed": route_settings.headers_allowed(d),
            "host": _host(d),
            "litellm": f"{d.deployment.litellm_model}",
            "own_headers": sorted(d.deployment.extra_headers, key=str.lower),
            "accounts": len(accs),
            "groups": [g["name"] for g in group_list(accs)],
            "settings": route_settings.public(route_set.get(pid)),
        }
    return {
        "models": rows,
        "makers": makers,
        "routes": routes,
        "short_names": [{"name": k, "target": v} for k, v in sorted(short.items())],
        "model_settings": {k: route_settings.timeouts(v) for k, v in sorted(model_set.items())},
        "gateway": route_settings.GATEWAY,
        "source": {"name": cat[0], "updated_at": cat[1].isoformat()} if cat else None,
    }


# ---------------------------------------------------------------- short names
class ShortName(StrictBody):
    target: str


@router.put("/short-names/{name}")
async def set_short_name(name: str, body: ShortName, who: pauth.Writer) -> dict:
    """Scenarios "Short name added", "Short name across providers refused"."""
    name, target = name.strip(), body.target.strip()
    if not name or "/" in name or len(name) > 64:
        raise _bad("A short name is one word without a slash.")
    async with runtime.get().db() as session:
        names = await _short_names(session)
        old = names.get(name)
        if old and old.split("/", 1)[0] != target.split("/", 1)[0]:
            raise _bad("A short name can't switch provider.")
        if target not in await _served(session) and served.lookup(target) is None:
            raise _bad(f"No account serves {target}.")
        names[name] = target
        await route_settings.store(session, SHORT_NAMES, names)
        audit.record(
            session,
            actor=who.user_id,
            action="short_name.set",
            source=SOURCE,
            object_type="short_name",
            object_id=name,
            before={"target": old} if old else None,
            after={"target": target},
        )
        await session.commit()
    await _mirror(ledger_keys.cfg_short_names(), names)
    return {"name": name, "target": target}


@router.delete("/short-names/{name}")
async def delete_short_name(name: str, who: pauth.Writer) -> dict:
    async with runtime.get().db() as session:
        names = await _short_names(session)
        old = names.pop(name, None)
        if old is None:
            raise KeyConnectError(404, Code.NOT_FOUND, "Short name not found")
        await route_settings.store(session, SHORT_NAMES, names)
        audit.record(
            session,
            actor=who.user_id,
            action="short_name.remove",
            source=SOURCE,
            object_type="short_name",
            object_id=name,
            before={"target": old},
        )
        await session.commit()
    await _mirror(ledger_keys.cfg_short_names(), names)
    return {"ok": True}


# ---------------------------------------------------------------- model settings
class Timeouts(StrictBody):
    timeout: int | None = None
    stream_timeout: int | None = None
    was: dict[str, Any] | None = None


def _check_timeouts(body: Timeouts) -> None:
    try:
        route_settings.check_timeouts(body.timeout, body.stream_timeout, route_settings.GATEWAY["timeout"])
    except route_settings.SettingsError as e:
        raise _bad(e.message, e.field) from None


@router.put("/model-settings/{model_id:path}")
async def set_model_settings(model_id: str, body: Timeouts, who: pauth.Writer) -> dict:
    """Scenarios "Slow reasoning model", "Out-of-range timeout refused": the dated versions inherit at request time."""
    async with runtime.get().db() as session:
        if model_id not in await _served(session):
            raise KeyConnectError(404, Code.NOT_FOUND, "No such model")
        _check_timeouts(body)
        new = route_settings.timeouts(body.model_dump())
        if not new:
            raise _bad("Set a timeout, or clear the settings.")
        stored = await route_settings.load(session, route_settings.MODEL_KEY)
        old = stored.get(model_id)
        _check_unchanged(body.was, route_settings.timeouts(old))
        stored[model_id] = new
        await route_settings.store(session, route_settings.MODEL_KEY, stored)
        audit.record(
            session,
            actor=who.user_id,
            action="model_settings.set",
            source=SOURCE,
            object_type="model_settings",
            object_id=model_id,
            before=route_settings.timeouts(old) or None,
            after=new,
        )
        await session.commit()
    await _mirror(ledger_keys.cfg_model_settings(), stored)
    return new


@router.delete("/model-settings/{model_id:path}")
async def clear_model_settings(model_id: str, who: pauth.Writer, body: Clear | None = None) -> dict:
    async with runtime.get().db() as session:
        stored = await route_settings.load(session, route_settings.MODEL_KEY)
        old = stored.pop(model_id, None)
        _check_unchanged(body.was if body else None, route_settings.timeouts(old))
        if old is None:
            raise KeyConnectError(404, Code.NOT_FOUND, "No settings for this model")
        await route_settings.store(session, route_settings.MODEL_KEY, stored)
        audit.record(
            session,
            actor=who.user_id,
            action="model_settings.clear",
            source=SOURCE,
            object_type="model_settings",
            object_id=model_id,
            before=route_settings.timeouts(old),
        )
        await session.commit()
    await _mirror(ledger_keys.cfg_model_settings(), stored)
    return {"ok": True}


# ---------------------------------------------------------------- route settings
class RouteSettings(StrictBody):
    timeout: int | None = None
    stream_timeout: int | None = None
    headers: dict[str, str | None] = Field(
        default_factory=dict
    )  # the whole desired set; a null value keeps the stored one
    was: dict[str, Any] | None = None


async def _route_definition(session: AsyncSession, provider: str) -> definitions.Definition:
    d = await definitions.active(session, provider)
    if d is None:
        raise KeyConnectError(404, Code.NOT_FOUND, "No such route")
    return d


def _checked_headers(d: definitions.Definition, wanted: dict[str, str | None], old: dict[str, str]) -> dict[str, str]:
    if not wanted:
        return {}
    if not route_settings.headers_allowed(d):
        raise _bad("Subscription sign-ins send only what the provider's own app sends.", "headers")
    if len(wanted) > route_settings.MAX_HEADERS:
        raise _bad(f"At most {route_settings.MAX_HEADERS} headers.", "headers")
    out: dict[str, str] = {}
    for name, value in wanted.items():
        if (msg := route_settings.header_name_error(name, d)) is not None:
            raise _bad(msg, "headers")
        if value is None:
            if name not in old:
                raise _bad("Enter a value.", "headers")
            out[name] = old[name]
        elif (msg := route_settings.header_value_error(value)) is not None:
            raise _bad(msg, "headers")
        else:
            out[name] = value
    return out


async def _push(
    session: AsyncSession, d: definitions.Definition, entry: dict[str, Any] | None, had_headers: bool
) -> None:
    """The route's settings into every deployment of its accounts (`/model/update` merges: timeouts always, headers
    whole, an emptied set sent as `{}`)."""
    params = route_settings.deployment_params(d, entry, _ring())
    body = {f: route_settings.effective(params, f) for f in ("timeout", "stream_timeout")}
    if "extra_headers" in params or had_headers:
        body["extra_headers"] = params.get("extra_headers", {})
    q = select(Account.deployment_id).where(
        Account.provider_id == d.id,
        Account.deployment_id.is_not(None),
        Account.status.notin_(("removed", "disconnected")),
    )
    ll = identity_service.get().ll
    try:
        for dep_id in sorted(d for d in (await session.execute(q)).scalars() if d):
            await acc_dep.update(session, ll, dep_id, acc_dep.params_body(dep_id, body))
    except LiteLLMError:
        await session.rollback()
        raise unavailable("LiteLLM did not take the change. Try again.") from None


@router.put("/route-settings/{provider}")
async def set_route_settings(provider: str, body: RouteSettings, who: pauth.Writer) -> dict:
    """Scenarios "Egress token kept secret", "Credential header refused", "Saved route settings reach every account"."""
    async with runtime.get().db() as session:
        d = await _route_definition(session, provider)
        try:
            route_settings.check_timeouts(body.timeout, body.stream_timeout, route_settings.GATEWAY["timeout"])
        except route_settings.SettingsError as e:
            raise _bad(e.message, e.field) from None
        ring = _ring()
        stored = await route_settings.load(session, route_settings.ROUTE_KEY)
        old = stored.get(provider)
        _check_unchanged(body.was, route_settings.public(old))
        headers = _checked_headers(d, body.headers, route_settings.open_headers(old, ring))
        entry = {**route_settings.timeouts(body.model_dump()), **route_settings.seal_headers(headers, ring)}
        stored[provider] = entry
        await route_settings.store(session, route_settings.ROUTE_KEY, stored)
        await _push(session, d, entry, bool(route_settings.header_names(old)))
        audit.record(
            session,
            actor=who.user_id,
            action="route_settings.set",
            source=SOURCE,
            object_type="route_settings",
            object_id=provider,
            before=route_settings.public(old) if old else None,
            after=route_settings.public(entry),
        )
        await session.commit()
    return route_settings.public(entry)


@router.delete("/route-settings/{provider}")
async def clear_route_settings(provider: str, who: pauth.Writer, body: Clear | None = None) -> dict:
    async with runtime.get().db() as session:
        d = await _route_definition(session, provider)
        stored = await route_settings.load(session, route_settings.ROUTE_KEY)
        old = stored.pop(provider, None)
        _check_unchanged(body.was if body else None, route_settings.public(old))
        if old is None:
            raise KeyConnectError(404, Code.NOT_FOUND, "No settings for this route")
        await route_settings.store(session, route_settings.ROUTE_KEY, stored)
        await _push(session, d, None, bool(route_settings.header_names(old)))
        audit.record(
            session,
            actor=who.user_id,
            action="route_settings.clear",
            source=SOURCE,
            object_type="route_settings",
            object_id=provider,
            before=route_settings.public(old),
        )
        await session.commit()
    return {"ok": True}
