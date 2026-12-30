"""Read models for the sharing routes: gifts, asks, askable group accounts, queue items."""

import math
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, Ask, Gift, Group
from . import asks as asks_mod
from . import rules, store

OUTGOING_DAYS = 14


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


async def gift_out(session: AsyncSession, g: Gift, a: Account, people: dict[str, dict[str, str]]) -> dict[str, Any]:
    return {
        "gift_id": g.id,
        "account_id": a.id,
        "account_label": a.label,
        "provider_name": await store.provider_name(session, a),
        "giver": people[g.giver_id],
        "receiver": people[g.receiver_id],
        "amount": g.amount,
        "unit": g.unit,
        "window_label": await store.label(session, a),
        "status": "active" if a.status == "active" else "paused",
        "left_pct": None,
        "used_pct": None,
        "reset_at": None,
        "ends_at": _iso(g.ends_at),
    }


async def gifts(session: AsyncSession, user_id: str) -> dict[str, list[dict[str, Any]]]:
    q = (
        select(Gift, Account)
        .join(Account, Account.id == Gift.account_id)
        .where(Gift.status != "ended", (Gift.receiver_id == user_id) | (Gift.giver_id == user_id))
        .order_by(Gift.approved_at, Gift.id)
    )
    rows = (await session.execute(q)).all()
    people = await store.people(session, {u for g, _ in rows for u in (g.giver_id, g.receiver_id)})
    out: dict[str, list[dict[str, Any]]] = {"received": [], "given": []}
    for g, a in rows:
        out["received" if g.receiver_id == user_id else "given"].append(await gift_out(session, g, a, people))
    return out


async def ask_out(
    session: AsyncSession, ask: Ask, a: Account, people: dict[str, dict[str, str]], incoming: bool, now: datetime
) -> dict[str, Any]:
    status = ask.status
    if status == "open" and ask.expires_at <= now:
        status = "expired"
    out = {
        "ask_id": ask.id,
        "account_id": a.id,
        "account_label": a.label,
        "provider_name": await store.provider_name(session, a),
        "asker": people[ask.asker_id],
        "owner": people[ask.owner_id],
        "amount": ask.amount,
        "unit": ask.unit,
        "duration": rules.duration_api(ask.duration),
        "window_label": await store.label(session, a),
        "message": ask.message,
        "status": status,
        "created_at": _iso(ask.created_at),
        "max_give": None,
        "room_ok": None,
    }
    if incoming:
        room_left = await store.room(session, a)
        out["max_give"] = rules.max_give(room_left, a.plan, a.weekly_budget_usd)
        out["room_ok"] = rules.room_ok(room_left, a.plan, a.weekly_budget_usd)
    return out


async def asks(session: AsyncSession, user_id: str, now: datetime) -> dict[str, list[dict[str, Any]]]:
    """Incoming: open, unexpired asks to the user's accounts. Outgoing: the user's asks of the last 14 days."""
    incoming_q = (
        select(Ask, Account)
        .join(Account, Account.id == Ask.account_id)
        .where(Ask.owner_id == user_id, Ask.status == "open", Ask.expires_at > now)
        .order_by(Ask.created_at)
    )
    outgoing_q = (
        select(Ask, Account)
        .join(Account, Account.id == Ask.account_id)
        .where(Ask.asker_id == user_id, Ask.created_at > now - timedelta(days=OUTGOING_DAYS))
        .order_by(Ask.created_at)
    )
    inc = (await session.execute(incoming_q)).all()
    outg = (await session.execute(outgoing_q)).all()
    people = await store.people(session, {u for x, _ in (*inc, *outg) for u in (x.asker_id, x.owner_id)})
    return {
        "incoming": [await ask_out(session, x, a, people, True, now) for x, a in inc],
        "outgoing": [await ask_out(session, x, a, people, False, now) for x, a in outg],
    }


async def askable(session: AsyncSession, user_id: str, group_id: str, now: datetime) -> list[dict[str, Any]]:
    """Other members' accounts in the group that can take gifts, then those of people linked by an ask-only group
    (`group_name`, `ask_only`), with why an ask is not possible. Within each group: the caller's latest ask on the
    account first (`last_asked_at`, newest first), then never-asked accounts by most room left (`left_pct`)."""
    linked = await store.linked_people(session, user_id, group_id)
    q = (
        select(Account)
        .where(
            (Account.group_id == group_id) | Account.owner_id.in_(linked),
            Account.owner_id != user_id,
            Account.status != "disconnected",
        )
        .order_by(Account.connected_at, Account.id)
    )
    accounts = [  # personal accounts only: a group account (no owner) is never askable
        (a, a.owner_id)
        for a in (await session.execute(q)).scalars()
        if a.owner_id is not None and rules.has_gifts(a.plan)
    ]
    names = {g.id: g.name for g in (await session.execute(select(Group))).scalars()}
    people = await store.people(session, {owner for _, owner in accounts})
    open_asks = {
        x.account_id: x
        for x in (
            await session.execute(
                select(Ask).where(Ask.asker_id == user_id, Ask.status == "open", Ask.expires_at > now)
            )
        ).scalars()
    }
    last_asked = dict(
        (
            await session.execute(
                select(Ask.account_id, func.max(Ask.created_at)).where(Ask.asker_id == user_id).group_by(Ask.account_id)
            )
        ).all()
    )
    out: list[dict[str, Any]] = []
    for a, owner in accounts:
        home = await store.group_of(session, owner)
        if home is None or home != a.group_id or (home != group_id and owner not in linked):
            continue
        r = await store.group_rules(session, home)
        reason = asks_mod.why_not_askable(a)
        if reason is None and a.id in open_asks:
            reason = f"Asked for {rules.fmt_amount(open_asks[a.id].amount, open_asks[a.id].unit)}"
        if reason is None and await asks_mod.said_no_recently(session, user_id, a.id, now):
            reason = asks_mod.SAID_NO
        given = store.given(await store.live_gifts(session, a.id))
        room_left = rules.room(r, a.plan, a.weekly_budget_usd, a.limit_pct, given)
        if reason is None and not rules.room_ok(room_left, a.plan, a.weekly_budget_usd):
            reason = asks_mod.NO_ROOM_TO_ASK
        out.append(
            {
                "account_id": a.id,
                "label": a.label,
                "provider_name": await store.provider_name(session, a),
                "owner": people[owner],
                "unit": rules.unit(a.plan),
                "window_label": await store.label(session, a),
                "max_amount": rules.biggest(r, a.plan, a.weekly_budget_usd),
                "can_ask": reason is None,
                "reason": reason,
                "left_pct": rules.room_pct(a.plan, a.weekly_budget_usd, a.limit_pct, given),
                "group_name": None if home == group_id else names.get(home, home),
                "ask_only": home != group_id,
                "last_asked_at": _iso(last_asked.get(a.id)),
            }
        )
    out.sort(key=lambda x: -x["left_pct"])
    out.sort(key=lambda x: -last_asked[x["account_id"]].timestamp() if x["last_asked_at"] else math.inf)
    out.sort(key=lambda x: (x["ask_only"], x["group_name"] or ""))  # stable: home group first
    return out


def queue_item(item: str, new_gifts: set[str]) -> dict[str, Any]:
    kind, _, ref = item.partition(":")
    if kind == "own":
        return {"kind": "own", "account_id": uuid.UUID(ref)}
    if kind == "gift":
        return {"kind": "gift", "gift_id": uuid.UUID(ref), "new": ref in new_gifts}
    return {"kind": "spare"}
