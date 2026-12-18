"""Account rows and their redis-kc mirror (`kc:acct:*`, `kc:group:*:accounts`, `kc:deploy:*`).

The strategy reads accounts only from redis-kc (cycle-3 F7), so every account change ends with
`mirror(...)`. Refresh failure fields are mirrored too: the strategy applies the "refresh failing" rule
itself (3.28) from `refresh_failures`, `refresh_first_fail_ms` and `token_expires_ms`.
"""

import uuid
from datetime import datetime
from typing import Any

import redis.asyncio
from keyconnect_plugin.ledger import keys
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, AccountCredential, GroupSharingRules
from ..identity import rules as sharing_rules
from . import definitions

GONE = ("disconnected",)


def ms(t: datetime | None) -> int:
    return int(t.timestamp() * 1000) if t else 0


async def mirror(r: redis.asyncio.Redis, a: Account, cred: AccountCredential | None) -> None:
    aid = str(a.id)
    key = keys.account(account_id=aid)
    old_group = await r.hget(key, "group")
    p = r.pipeline(transaction=True)
    if old_group and old_group != (a.group_id or ""):
        p.srem(keys.group_accounts(group_id=old_group), aid)
    if a.status in GONE:
        if a.group_id:
            p.srem(keys.group_accounts(group_id=a.group_id), aid)
        if a.shared_all:  # D18: listed in every group of its caps
            for g in await r.hkeys(keys.shared_caps(account_id=aid)):
                p.srem(keys.group_accounts(group_id=g), aid)
            p.delete(keys.shared_caps(account_id=aid))
        p.delete(key, keys.account_models(account_id=aid))
        if a.deployment_id:
            p.delete(keys.deployment_account(deployment_id=a.deployment_id))
        await p.execute()
        return
    fields = {
        "owner": a.owner_id or "",  # "" = a group account (D24): spare tokens only
        "group": a.group_id or "",
        "provider": a.provider_id,
        "family": a.family,
        "plan": a.plan,
        "status": a.status,
        "deployment_id": a.deployment_id or "",
        "token_expires_ms": ms(cred.access_expires_at) if cred else 0,
        "refresh_failures": cred.refresh_failures if cred else 0,
        "refresh_first_fail_ms": ms(cred.first_failure_at) if cred else 0,
        "sharing": "1" if a.sharing_enabled else "0",
        "limit_pct": "" if a.limit_pct is None else a.limit_pct,
        "leftovers": "1" if a.leftovers_enabled else "0",
        "weekly_budget_usd": a.weekly_budget_usd or 0,
        "shared_all": "1" if a.shared_all else "0",  # D18: groups and caps in `shared_caps` (`shared.mirror_caps`)
    }
    if cred is not None and not cred.deployment_synced:
        # the gateway still holds the old token: keep its expiry; it serves until then (one failure, so
        # only the "expired while failing" rule applies, never the 3-failures/15-min one) (6.57)
        del fields["token_expires_ms"]
        fields["refresh_failures"] = 1
    p.hset(key, mapping={k: str(v) for k, v in fields.items()})
    kind = definitions.quota_headers(a.provider_id)  # the success hook parses these headers (absent = none)
    if kind == "none":
        p.hdel(key, "quota_headers")
    else:
        p.hset(key, "quota_headers", kind)
    mk = keys.account_models(account_id=aid)
    p.delete(mk)
    if a.models:
        p.sadd(mk, *a.models)
    if a.deployment_id:
        p.set(keys.deployment_account(deployment_id=a.deployment_id), aid)
    if a.group_id:
        p.sadd(keys.group_accounts(group_id=a.group_id), aid)
    await p.execute()


async def load(session: AsyncSession, account_id: uuid.UUID, *, lock: bool = False) -> Account | None:
    q = select(Account).where(Account.id == account_id)
    if lock:
        q = q.with_for_update()
    return (await session.execute(q)).scalar_one_or_none()


async def default_limit(
    session: AsyncSession, group_id: str | None, provider_id: str, family: str, plan: str
) -> int | None:
    """New account limit: the group default, lowered to the provider's highest limit (quota "New account
    defaults"); concurrency and unlimited plans have no limit (7.40)."""
    if plan in NO_LIMIT_PLANS:
        return None
    rules = await group_rules(session, group_id)
    limit = int(rules["defaultLimit"])
    bound = provider_highest(rules, provider_id, family)
    return min(limit, bound) if bound is not None else limit


NO_LIMIT_PLANS = ("rate_limited", "unlimited")


async def group_rules(session: AsyncSession, group_id: str | None) -> dict[str, Any]:
    """The group's valid sharing rules over the realm defaults."""
    row = await session.get(GroupSharingRules, group_id) if group_id else None
    return {**sharing_rules.DEFAULTS, **(row.rules if row and row.valid else {})}


def provider_highest(rules: dict[str, Any], provider_id: str, family: str) -> int | None:
    phl = rules.get("providerHighestLimit") or {}
    bound = phl.get(provider_id, phl.get(family))  # keyed by provider id or billing family
    return None if bound is None else int(bound)
