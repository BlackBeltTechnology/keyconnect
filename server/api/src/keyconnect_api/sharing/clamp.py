"""Lowered bounds clamp stored values (quota; litellm-admin). Called by the membership sync after it stored
a group's new valid rules: `apply_bounds(session, group_id)` clamps every account of the group in the
caller's transaction. Each change is audited and notified; system clamps ignore the owner's minimum."""

from dataclasses import dataclass
from typing import Any

from keyconnect_plugin.events import AppEventType
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Account, Gift
from . import gifts, mirror, notify, queue, rules, service, store

SOURCE = "sync:sharing_rules"


@dataclass(frozen=True)
class Planned:
    """One account the clamp would change: its new limit and gift amounts (`rules.Clamp`), with the live gifts."""

    account: Account
    live: list[Gift]
    result: rules.Clamp
    owner: str  # only personal accounts are clamped (D24)


async def plan_clamps(session: AsyncSession, group_id: str, r: dict[str, Any] | None = None) -> list[Planned]:
    """What `apply_bounds` would change under rules `r` (default: the group's stored rules); writes nothing
    (design D10: the plugin's preview and the save use the same plan)."""
    r = r if r is not None else await store.group_rules(session, group_id)
    q = select(Account).where(Account.group_id == group_id, Account.status != "disconnected").order_by(Account.id)
    out = []
    for a in list((await session.execute(q)).scalars()):
        if not rules.has_gifts(a.plan) or a.owner_id is None:  # bounds protect owners; a group account has none (D24)
            continue
        live = await store.live_gifts(session, a.id)
        budget = a.weekly_budget_usd
        result = rules.clamp(
            a.limit_pct,
            [rules.GiftAmount(g.id, rules.unit_to_pct(g.amount, a.plan, budget), i) for i, g in enumerate(live)],
            int(r["highestLimit"]),
            store.provider_bound(r, a),
            int(r["biggestGift"]),
        )
        if result.limit_pct is not None or result.gifts:
            out.append(Planned(a, live, result, a.owner_id))
    return out


async def apply_bounds(session: AsyncSession, group_id: str) -> int:
    """Returns the number of changes (limits and gifts). `spareMovable` off also moves the spare tokens last in
    every member's queue (`queue.spare_last`)."""
    now = service.now_dt()
    if not (await store.group_rules(session, group_id)).get("spareMovable", True):
        await queue.spare_last(session, group_id)
    await session.execute(
        select(Account.id).where(Account.group_id == group_id, Account.status != "disconnected").with_for_update()
    )
    n = 0
    for p in await plan_clamps(session, group_id):
        a, live, result, budget = p.account, p.live, p.result, p.account.weekly_budget_usd
        if result.limit_pct is not None:
            before = a.limit_pct
            a.limit_pct = result.limit_pct
            audit.record(
                session,
                actor="system",
                action="sharing.clamp",
                source=SOURCE,
                object_type="account",
                object_id=str(a.id),
                group_id=group_id,
                before={"limit_pct": before},
                after={"limit_pct": a.limit_pct},
            )
            await notify.emit(
                session, p.owner, AppEventType.LIMIT_CLAMPED, {"account_id": str(a.id), "limit_pct": a.limit_pct}
            )
            mirror.mark(session, accounts=[a.id])
            n += 1
        for g in live:
            if g.id not in result.gifts:
                continue
            new = rules.pct_to_unit(result.gifts[g.id], a.plan, budget)
            if new <= 0:
                await gifts.end(session, g, "clamp", now, actor="system", source=SOURCE)
            else:
                await gifts.change(session, g, new, actor="system", source=SOURCE, reason="clamp")
                await notify.emit(
                    session,
                    g.giver_id,
                    AppEventType.GIFT_CHANGED,
                    {
                        "gift_id": str(g.id),
                        "account_id": str(a.id),
                        "amount": str(new),
                        "unit": g.unit,
                        "reason": "clamp",
                    },
                )
            n += 1
    return n
