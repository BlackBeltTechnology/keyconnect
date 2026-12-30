"""Read models for the account routes: own accounts (desktop) and group accounts (web). Never touches
credentials; the bodies carry no token field at all (6.15)."""

import math
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, AccountCredential, Gift, QuotaSnapshot, User
from . import definitions, quota, service, store

WINDOW_LABEL = {"5h": "every 5 hours", "1d": "every day", "7d": "every week", "1mo": "every month"}
WINDOW_ORDER = list(WINDOW_LABEL)


def _iso(t: Any) -> str | None:
    return t.isoformat() if t else None


def api_status(a: Account) -> str:
    return "removed" if a.status == "disconnected" else a.status  # disconnect still deleting the deployment


async def _people(session: AsyncSession, ids: set[str]) -> dict[str, dict[str, str]]:
    if not ids:
        return {}
    rows = (await session.execute(select(User.id, User.display_name, User.username).where(User.id.in_(ids)))).all()
    return {uid: {"user_id": uid, "name": name or username} for uid, name, username in rows}


async def _windows(
    session: AsyncSession, ids: list[uuid.UUID], now: float | None = None
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Snapshots per account; one older than min(2 window lengths, 2 h) reads `known: false` ("Usage unknown").
    `last_used_pct` and `observed_at` keep the last known value and its time, also when stale (desktop-client 9.11)."""
    out: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    if ids:
        now = service.get().now() if now is None else now
        rows = (await session.execute(select(QuotaSnapshot).where(QuotaSnapshot.account_id.in_(ids)))).scalars()
        for q in rows:
            known = not quota.stale(q.window, q.observed_at.timestamp(), now)
            out[q.account_id].append(
                # unknown: no percentage anywhere (usage-kpis "Usage unknown"); a stale one may be past its reset
                {
                    "window": q.window,
                    "used_pct": q.used_pct if known else None,
                    "reset_at": _iso(q.reset_at),
                    "known": known,
                    "last_used_pct": q.used_pct,
                    "observed_at": _iso(q.observed_at),
                }
            )
    for ws in out.values():
        ws.sort(key=lambda w: WINDOW_ORDER.index(w["window"]) if w["window"] in WINDOW_ORDER else 99)
    return out


async def _listed(session: AsyncSession, *where: Any) -> list[Account]:
    """Accounts not gone; a disconnected account stays listed until its deployment delete succeeded."""
    q = (
        select(Account)
        .outerjoin(AccountCredential)
        .where(*where, (Account.status != "disconnected") | AccountCredential.account_id.is_not(None))
        .order_by(Account.connected_at, Account.id)
    )
    return list((await session.execute(q)).scalars())


async def provider_names(session: AsyncSession, provider_ids: set[str]) -> dict[str, str]:
    """Provider display names ("Claude") by id; an unknown id shows as itself."""
    out = {}
    for pid in provider_ids:
        d = await definitions.active(session, pid)
        out[pid] = d.name if d is not None else pid
    return out


def _base(a: Account, windows: list[dict[str, Any]], names: dict[str, str]) -> dict[str, Any]:
    return {
        "id": a.id,
        "label": a.label,
        "provider": a.provider_id,
        "provider_name": names.get(a.provider_id, a.provider_id),
        "family": a.family,
        "plan": a.plan,
        "status": api_status(a),
        "sharing_enabled": a.sharing_enabled,
        "limit_pct": a.limit_pct,
        "windows": windows,
    }


async def own(session: AsyncSession, user_id: str, account_ids: list[uuid.UUID] | None = None) -> list[dict[str, Any]]:
    """The owner's accounts; with `account_ids`, those accounts (group accounts for their admins, D24: no owner,
    `managed_by` set, limit 10..100 since the owners' bounds protect owners)."""
    accounts = await _listed(
        session, Account.owner_id == user_id if account_ids is None else Account.id.in_(account_ids)
    )
    ids = [a.id for a in accounts]
    wins = await _windows(session, ids)
    gifts: dict[uuid.UUID, list[Gift]] = defaultdict(list)
    if ids:
        q = select(Gift).where(Gift.account_id.in_(ids), Gift.status != "ended").order_by(Gift.approved_at)
        for g in (await session.execute(q)).scalars():
            gifts[g.account_id].append(g)
    people = await _people(
        session, {g.receiver_id for gs in gifts.values() for g in gs} | {a.managed_by for a in accounts if a.managed_by}
    )
    names = await provider_names(session, {a.provider_id for a in accounts})
    rules: dict[str | None, dict[str, Any]] = {}
    out = []
    for a in accounts:
        if a.group_id not in rules:
            rules[a.group_id] = await store.group_rules(session, a.group_id)
        ws = wins.get(a.id, [])
        known = [w["used_pct"] for w in ws if w["used_pct"] is not None]
        lo = hi = None
        if a.plan not in store.NO_LIMIT_PLANS and a.owner_id is None:
            lo, hi = 10, 100
        elif a.plan not in store.NO_LIMIT_PLANS:
            given = sum((g.amount for g in gifts[a.id] if g.unit == "pct"), Decimal(0))
            lo = max(10, 5 * math.ceil(given / 5))
            r = rules[a.group_id]
            phl = store.provider_highest(r, a.provider_id, a.family)
            hi = int(r["highestLimit"]) if phl is None else min(int(r["highestLimit"]), phl)
        longest = max((w["window"] for w in ws if w["window"] in WINDOW_LABEL), key=WINDOW_ORDER.index, default="7d")
        out.append(
            {
                **_base(a, ws, names),
                "paused_by": a.paused_by if a.status == "paused" else None,
                "left_pct": 100 - max(known) if known else None,
                "leftovers_enabled": a.leftovers_enabled,
                "limit_min_pct": lo,
                "limit_max_pct": hi,
                "weekly_budget_usd": a.weekly_budget_usd,
                "plan_name": a.plan_name or None,
                "fee_usd": a.subscription_fee_usd,
                "fee_by_owner": a.fee_by_owner,
                "provider_email": a.provider_email,
                "managed_by": people.get(a.managed_by) if a.owner_id is None and a.managed_by else None,
                "gifts_given": [
                    {
                        "gift_id": g.id,
                        "receiver": people[g.receiver_id],
                        "amount": g.amount,
                        "unit": g.unit,
                        "window_label": "every week" if g.unit == "usd" else WINDOW_LABEL[longest],
                        "ends_at": _iso(g.ends_at),
                    }
                    for g in gifts[a.id]
                ],
            }
        )
    return out


async def group(session: AsyncSession, group_id: str, account_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    where: list[ColumnElement[bool]] = [(Account.group_id == group_id) | Account.shared_all.is_(True)]
    if account_id is not None:
        where.append(Account.id == account_id)
    accounts = await _listed(session, *where)
    if any(a.shared_all for a in accounts):  # D18: only while the group has a cap on it
        from . import shared

        groups = await shared.live_groups(session)
        accounts = [
            a
            for a in accounts
            if not a.shared_all or shared.effective(a.shared_caps or {}, groups).get(group_id, 0) > 0
        ]
    wins = await _windows(session, [a.id for a in accounts])
    people = await _people(session, {u for a in accounts for u in (a.owner_id, a.managed_by) if u})
    names = await provider_names(session, {a.provider_id for a in accounts})
    return [
        {
            **_base(a, wins.get(a.id, []), names),
            "owner": people[a.owner_id] if a.owner_id else None,  # None: a group account (D24)
            "managed_by": people.get(a.managed_by)
            if a.owner_id is None and a.managed_by and not a.shared_all
            else None,
            "shared_all": a.shared_all,  # "Shared with all groups" (D18)
        }
        for a in accounts
    ]
