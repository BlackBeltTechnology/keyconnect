"""Providers shared with all groups (change group-admins-and-admin-plugin D18; subscription-accounts "Realm admin
connects a provider shared with all groups", "Shared providers are last in the order and capped per group").

A realm admin connects an API key or a sign-in (D30) as one deployment with no owner and no group
(`accounts.shared_all`). Every live group may use it after its own accounts and spare tokens, up to its cap: a percent
of the weekly budget (key) or of every limit window (sign-in).
`shared_caps` holds the realm admin's choices per group id, `"*"` for every group without its own; without either a
group gets an even split (100 / number of groups). `mirror_caps` writes the effective caps to redis-kc and lists the
account in each group's account set by name (explicit, never a wildcard; a deleted group is dropped). It runs after a
connect, a cap change, a group create or delete (`Sync.converge_group`) and at the redis-kc rehydrate.
"""

import uuid
from datetime import datetime
from typing import Any

import redis.asyncio
from keyconnect_plugin.ledger import keys
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Account, Group, PendingLogin, RequestEventRow
from ..errors import Code, KeyConnectError
from . import definitions, logins, scope, store
from .definitions import Definition
from .service import Deps

EVERY = "*"  # `shared_caps` key: the cap of every group without its own
TERMS = "Confirm the provider-terms warning first."
# the picker's first choices, in this order (admin-plugin "Shared provider picker")
POPULAR = (
    "anthropic_api",
    "openai_api",
    "deepseek",
    "mistral",
    "openrouter",
    "gemini_api",
    "xai",
    "groq",
    "azure",
    "bedrock",
    "zai_glm",
    "zai_api",
    "moonshot",
)


def _bad(message: str, status: int = 400) -> KeyConnectError:
    return KeyConnectError(status, Code.BAD_REQUEST if status != 404 else Code.NOT_FOUND, message)


def _check_pct(v: Any) -> int:
    if type(v) is not int or not 0 <= v <= 100:
        raise _bad("Use a whole percent from 0 to 100.")
    return v


def effective(caps: dict[str, int], group_ids: list[str]) -> dict[str, float]:
    """Each live group's cap in percent of the weekly budget: its own, else `*`, else an even split."""
    even = round(100 / len(group_ids), 2) if group_ids else 0.0
    return {g: float(caps.get(g, caps.get(EVERY, even))) for g in group_ids}


async def live_groups(session: AsyncSession) -> list[str]:
    return list(
        (await session.execute(select(Group.id).where(Group.deleted_at.is_(None)).order_by(Group.id))).scalars()
    )


def _num(v: float) -> str:
    return f"{v:g}"


async def mirror_caps(session: AsyncSession, r: redis.asyncio.Redis) -> int:
    """Write every live shared provider's effective caps and list it in exactly those groups. Returns the count."""
    groups = await live_groups(session)
    q = select(Account).where(Account.shared_all.is_(True), Account.status.not_in(store.GONE))
    rows = list((await session.execute(q)).scalars())
    for a in rows:
        aid = str(a.id)
        caps = effective(a.shared_caps or {}, groups)
        k = keys.shared_caps(account_id=aid)
        before = set(await r.hkeys(k))
        p = r.pipeline(transaction=True)
        p.delete(k)
        if caps:
            p.hset(k, mapping={g: _num(v) for g, v in caps.items()})
        for g in before - set(caps):
            p.srem(keys.group_accounts(group_id=g), aid)
        for g in caps:
            p.sadd(keys.group_accounts(group_id=g), aid)
        await p.execute()
    return len(rows)


def _sign_in(d: Definition) -> str:
    if d.login == "api_key":
        return "api_key"
    return "device" if d.login == "device" or d.device_code_fallback else "paste"


def _needs_terms(d: Definition) -> bool:
    """A personal plan (sign-in or plan key): sharing it with a company may break the provider's terms."""
    return not d.needs_weekly_budget


async def catalogue(session: AsyncSession) -> list[dict[str, Any]]:
    """Every provider a realm admin can share, sign-ins first; `popular` = its place among the first choices."""
    return [
        {
            "id": d.id,
            "name": d.name,
            "sign_in": _sign_in(d),
            "terms": _needs_terms(d),
            "needs_weekly_budget": d.needs_weekly_budget,
            "popular": POPULAR.index(d.id) + 1 if d.id in POPULAR else None,
            "fields": [f.model_dump() for f in d.form] if d.login == "api_key" else [],
        }
        for d in await definitions.offered(session)
        if d.plan in logins.SHARED_PLANS
    ]


async def _definition(deps: Deps, provider_id: str) -> Definition:
    async with deps.sessions() as session:
        d = await definitions.active(session, provider_id)
    if d is None or not d.offered:
        raise _bad("This provider can't be connected.", 404)
    if d.plan not in logins.SHARED_PLANS:
        raise _bad("This provider has no budget or limit to share between groups.", 422)
    return d


# ---------------------------------------------------------------- sign-ins (D30)
async def start_login(
    deps: Deps,
    actor: scope.Actor,
    provider_id: str,
    *,
    terms_confirmed: bool,
    group_cap_pct: Any = None,
    label: str | None = None,
) -> logins.Started:
    """A new sign-in for all groups (403 unless realm admin; 400 before the terms warning is confirmed): a device code
    where the provider has one, else the authorize URL whose loopback redirect goes to `login_redirect`."""
    scope.check_realm_admin(actor)
    d = await _definition(deps, provider_id)
    if not terms_confirmed:
        raise _bad(TERMS)
    options = {"group_cap_pct": None if group_cap_pct is None else _check_pct(group_cap_pct)}
    name = label if label and label.strip() else None
    st = await logins.start(deps, actor, "", d.id, None, None, _sign_in(d) == "device", label=name, shared=options)
    if st.kind == "device":
        logins.spawn_device_poller(deps, st.login_id)
    return st


async def relogin(deps: Deps, actor: scope.Actor, account_id: uuid.UUID) -> logins.Started:
    """ "Sign in again" by any realm admin; name, caps and usage stay."""
    scope.check_realm_admin(actor)
    async with deps.sessions() as session:
        a = await store.load(session, account_id)
    if a is None or not a.shared_all or a.status in store.GONE:
        raise _bad("Account not found", 404)
    d = await _definition(deps, a.provider_id)
    st = await logins.start(deps, actor, "", d.id, a.id, None, _sign_in(d) == "device", shared={})
    if st.kind == "device":
        logins.spawn_device_poller(deps, st.login_id)
    return st


async def _check_login(deps: Deps, actor: scope.Actor, login_id: uuid.UUID) -> None:
    """The actor's own open sign-in for all groups, else 404 like any login."""
    scope.check_realm_admin(actor)
    async with deps.sessions() as session:
        login = await session.get(PendingLogin, login_id)
    if login is None or login.user_id != actor.user_id or not (login.options or {}).get("shared_all"):
        raise _bad("Sign-in not found", 404)


async def login_status(deps: Deps, actor: scope.Actor, login_id: uuid.UUID) -> logins.Status:
    await _check_login(deps, actor, login_id)
    return await logins.status(deps, actor.user_id, login_id)


async def login_redirect(deps: Deps, actor: scope.Actor, login_id: uuid.UUID, redirect_url: str) -> logins.Status:
    await _check_login(deps, actor, login_id)
    return await logins.finish_redirect(deps, actor.user_id, login_id, redirect_url)


async def login_cancel(deps: Deps, actor: scope.Actor, login_id: uuid.UUID) -> None:
    await _check_login(deps, actor, login_id)
    await logins.cancel(deps, actor.user_id, login_id)


async def connect(
    deps: Deps,
    actor: scope.Actor,
    provider_id: str,
    values: dict[str, Any],
    weekly_budget_usd: Any,
    group_cap_pct: Any = None,
    label: str | None = None,
    terms_confirmed: bool = False,
    managed: bool = True,
) -> Account:
    """Realm admins only (403); a sign-in provider 400 (`start_login`); a plan key needs the terms confirmed; the same
    checks as any API key (one call, endpoint
    policy, duplicate 409). `group_cap_pct` None = an even split, else the cap of every group. `label`: the account
    name (rules of `naming`); empty = "<Provider> (shared)"."""
    scope.check_realm_admin(actor)
    if _needs_terms(await _definition(deps, provider_id)) and not terms_confirmed:
        raise _bad(TERMS)
    label = label if label and label.strip() else None
    cap = None if group_cap_pct is None else _check_pct(group_cap_pct)
    a = await logins.connect_api_key(
        deps, actor, "", provider_id, values, weekly_budget_usd, None, label=label, shared_all=True, managed=managed
    )
    key = str(values.get("api_key") or "")
    async with deps.sessions() as session, session.begin():
        row = await store.load(session, a.id, lock=True)
        assert row is not None
        row.key_end = key[-4:] if len(key) >= 12 else None  # never most of a short secret
        if cap is not None:
            row.shared_caps = {EVERY: cap}
    async with deps.sessions() as session:
        await mirror_caps(session, deps.redis)
    return a


async def set_caps(
    sessions: Any, r: redis.asyncio.Redis, actor: scope.Actor, account_id: uuid.UUID, changes: dict[str, Any]
) -> dict[str, int]:
    """Per-group caps (group id or `*` -> percent 0..100, None = back to the default); audited
    `account.shared_caps`. Returns the stored caps."""
    scope.check_realm_admin(actor)
    async with sessions() as session, session.begin():
        a = await store.load(session, account_id, lock=True)
        if a is None or not a.shared_all or a.status in store.GONE:
            raise _bad("Account not found", 404)
        groups = set(await live_groups(session))
        caps = dict(a.shared_caps or {})
        for g, v in changes.items():
            if g != EVERY and g not in groups:
                raise _bad("Group not found", 404)
            if v is None:
                caps.pop(g, None)
            else:
                caps[g] = _check_pct(v)
        if caps != (a.shared_caps or {}):
            before, a.shared_caps = dict(a.shared_caps or {}), caps
            audit.record(
                session,
                actor=actor.user_id,
                action="account.shared_caps",
                source=actor.source,
                object_type="account",
                object_id=str(a.id),
                before={"caps": before},
                after={"caps": caps},
            )
    async with sessions() as session:
        await mirror_caps(session, r)
    return caps


async def group_window_pct(r: redis.asyncio.Redis, account_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, float]]:
    """Per shared sign-in: percent each group used, in the window where it used most (its cap holds in every one)."""
    out: dict[uuid.UUID, dict[str, float]] = {}
    for aid in account_ids:
        used = out.setdefault(aid, {})
        for w in await r.smembers(keys.account_windows(account_id=str(aid))):
            reset = await r.hget(keys.window(account_id=str(aid), window=w), "reset_ms")
            attr = await r.hgetall(keys.attribution(account_id=str(aid), window=w, reset_ms=reset or "0"))
            for field, v in attr.items():
                lane, _, group = str(field).partition(":")
                if lane == "shared":
                    used[group] = max(used.get(group, 0.0), float(v))
    return out


async def group_spend(session: AsyncSession, account_ids: list[uuid.UUID], since: datetime) -> dict[uuid.UUID, dict]:
    """Per shared provider: each group's spend (list price, or the actual cost when known) since `since`."""
    if not account_ids:
        return {}
    cost = func.coalesce(RequestEventRow.cost_actual_usd, RequestEventRow.cost_list_usd)
    q = (
        select(RequestEventRow.account_id, RequestEventRow.group_id, func.sum(cost))
        .where(RequestEventRow.account_id.in_(account_ids), RequestEventRow.ts >= since)
        .group_by(RequestEventRow.account_id, RequestEventRow.group_id)
    )
    out: dict[uuid.UUID, dict] = {}
    for aid, gid, usd in (await session.execute(q)).all():
        if aid is not None:  # the column is nullable; `in_(account_ids)` never matches NULL
            out.setdefault(aid, {})[gid] = float(usd or 0)
    return out
