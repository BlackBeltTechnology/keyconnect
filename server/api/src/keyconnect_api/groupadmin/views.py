"""Read views of "My group" (group-administration): members, sharing state, audit in words, spare-order preview.

Never credentials, provider emails, request content, link tokens, link ids or sort-key ids in what a group admin
reads (web-frontend "Group admin pages stay quiet and read plainly").
"""

import dataclasses
import uuid
from datetime import datetime
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin import routing, spare_order, state
from keyconnect_plugin.ledger import keys
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..accounts import views as account_views
from ..db.models import Account, Ask, AuditEvent, Device, Gift, Group, InviteLink, Membership, Role, User, WebSession
from ..errors import Code, KeyConnectError
from ..identity import store

# ------------------------------------------------------------------ members


async def members(session: AsyncSession, group_id: str) -> list[dict[str, Any]]:
    """Home members first (by name), then ask-only members with their home group; role and last activity."""
    web_seen = select(func.max(WebSession.last_seen_at)).where(WebSession.user_id == User.id).scalar_subquery()
    app_seen = select(func.max(Device.last_seen_at)).where(Device.user_id == User.id).scalar_subquery()
    q = (
        select(User, Membership.kind, store.home_of(), web_seen, app_seen)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.group_id == group_id)
    )
    rows = (await session.execute(q)).all()
    roles = {
        (r.user_id, r.role, r.group_id)
        for r in (await session.execute(select(Role).where(Role.user_id.in_([u.id for u, *_ in rows])))).scalars()
    }
    names = {g.id: g.name for g in (await session.execute(select(Group))).scalars()}
    out = []
    for u, kind, home, w, a in rows:
        seen = max((t for t in (w, a) if t is not None), default=None)
        role = (
            "realm_admin"
            if (u.id, store.ADMIN, None) in roles
            else "group_admin"
            if (u.id, store.GROUP_ADMIN, group_id) in roles
            else "member"
        )
        out.append(
            {
                "user_id": u.id,
                "name": u.display_name,
                "email": u.email if kind == store.HOME else None,
                "email_verified": u.email_verified,
                "kind": "home" if kind == store.HOME else "ask_only",
                "home_group": names.get(home) if home else None,
                "role": role,
                "status": u.status,
                "last_active_at": seen.isoformat() if seen else None,
            }
        )
    out.sort(key=lambda m: (m["kind"] != "home", m["name"].lower()))
    return out


# ------------------------------------------------------------------ sharing (read-only)


async def sharing(session: AsyncSession, group_id: str) -> dict[str, Any]:
    accounts = await account_views.group(session, group_id)
    for a in accounts:  # the group admin never sees the provider login's email
        a.pop("provider_email", None)
    people = {u.id: u.display_name for u in (await session.execute(select(User))).scalars()}
    q = (
        select(Gift, Account.label)
        .join(Account, Account.id == Gift.account_id)
        .where(Gift.group_id == group_id, Gift.status != "ended")
        .order_by(Gift.approved_at)
    )
    gifts = [
        {
            "giver": people.get(g.giver_id, ""),
            "receiver": people.get(g.receiver_id, ""),
            "account_label": label,
            "amount": float(g.amount),
            "unit": g.unit,
            "status": g.status,
            "ends_at": g.ends_at.isoformat() if g.ends_at else None,
        }
        for g, label in (await session.execute(q)).all()
    ]
    q2 = (
        select(Ask, Account.label)
        .join(Account, Account.id == Ask.account_id)
        .where(Ask.group_id == group_id, Ask.status == "open")
        .order_by(Ask.created_at)
    )
    asks = [
        {
            "asker": people.get(k.asker_id, ""),
            "owner": people.get(k.owner_id, ""),
            "account_label": label,
            "amount": float(k.amount),
            "unit": k.unit,
            "duration": k.duration,
            "expires_at": k.expires_at.isoformat(),
        }
        for k, label in (await session.execute(q2)).all()
    ]
    return {"accounts": accounts, "gifts": gifts, "asks": asks}


# ------------------------------------------------------------------ spare order in words


def order_words(order: list[dict[str, Any]] | None, people: dict[str, str]) -> str:
    """ "Ben first, then expiring tokens first": the shared sentence (`spare_order.sentence`, strategy names, never
    sort-key ids)."""
    return spare_order.sentence(order, people)


# ------------------------------------------------------------------ audit in words

ACTIONS = {
    "membership.join": "Joined",
    "membership.ask_only.add": "Ask-only member added",
    "membership.ask_only.remove": "Ask-only member removed",
    "membership.home": "Home group changed",
    "membership.group_deleted": "Group deleted",
    "role.grant": "Role given",
    "role.remove": "Role removed",
    "group.rules": "Sharing rules changed",
    "group.spare_order": "Spare order changed",
    "group.default_limit": "Default limit changed",
    "group.create": "Group created",
    "group.rename": "Group renamed",
    "invite_link.create": "Invite link created",
    "invite_link.revoke": "Invite link revoked",
    "sharing.clamp": "Limits lowered to the new bounds",
    "user.suspend": "Access suspended",
    "user.restore": "Access restored",
}


def _words(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, dict):
        return ", ".join(
            f"{'realm admin' if k == 'admin' else k.replace('_', ' ')} {_words(x)}"
            for k, x in v.items()
            if k not in ("outcome",)
        )
    if isinstance(v, list):
        return ", ".join(_words(x) for x in v)
    return str(v)


# the words of the Sharing rules page (server/web/src/views/group.js sharingView)
RULES = {
    "highestLimit": "Highest limit",
    "defaultLimit": "Default limit",
    "biggestGift": "Biggest gift",
    "leftoverMargin": "Leftover margin",
    "askExpiryDays": "Ask expiry",
    "providerHighestLimit": "Highest for",
    "sortKeys": "Options for whose tokens are used first",
    "spareOrder": "Whose tokens are used first",
    "spareMovable": "Members may use shared tokens before their own",
}


def _rule_words(rules: dict[str, Any], changed: list[str], people: dict[str, str]) -> str:
    """The changed rules only, "Highest limit 70%, Ask expiry 1 day"; an order that changed alone is its sentence."""
    out = []
    for k in changed:
        v = rules.get(k)
        if k == "spareOrder":
            words = order_words(v, people)
            out.append(words if len(changed) == 1 else f"{RULES[k]}: {words}")
        elif k == "sortKeys":
            out.append(f"{RULES[k]}: {', '.join(spare_order.KEY_LABELS.get(x, x) for x in v or [])}")
        elif k == "providerHighestLimit":
            out += [f"{RULES[k]} {'OpenAI' if p == 'openai' else p.capitalize()} {n}%" for p, n in (v or {}).items()]
        elif k == "askExpiryDays":
            out.append(f"{RULES[k]} {v} {'day' if v == 1 else 'days'}")
        elif k == "spareMovable":
            out.append(f"{RULES[k]}: {'no' if v is False else 'yes'}")  # absent in rules saved before the switch
        elif k in RULES and v is not None:
            out.append(f"{RULES[k]} {v}%")
    return ", ".join(out)


async def audit(
    session: AsyncSession,
    group_id: str,
    *,
    actor: str | None = None,
    action: str | None = None,
    since: datetime | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """The group's audit rows, newest first, in a member's words. Invite links by who made them and when (the link
    id only resolves to that); spare orders by strategy names; refused attempts marked."""
    q = select(AuditEvent).where(AuditEvent.group_id == group_id)
    if actor:
        q = q.where(AuditEvent.actor == actor)
    if action:
        q = q.where(AuditEvent.action == action)
    if since:
        q = q.where(AuditEvent.at >= since)
    rows = list((await session.execute(q.order_by(AuditEvent.at.desc(), AuditEvent.id.desc()).limit(limit))).scalars())
    people = {u.id: u.display_name for u in (await session.execute(select(User))).scalars()}
    link_ids = {r.object_id for r in rows if r.object_type == "invite_link" and r.object_id} | {
        str((r.after or {}).get("invite_link")) for r in rows if (r.after or {}).get("invite_link")
    }
    linkrows = {}
    ids = []
    for i in link_ids:
        try:
            ids.append(uuid.UUID(i))
        except ValueError:
            continue
    if ids:
        for il in (await session.execute(select(InviteLink).where(InviteLink.id.in_(ids)))).scalars():
            linkrows[str(il.id)] = il
    out = []
    for r in rows:
        after, before = dict(r.after or {}), dict(r.before or {})
        refused = after.get("outcome") == "refused"
        words = ACTIONS.get(r.action, r.action.replace(".", " ").replace("_", " ").capitalize())
        subject = people.get(r.object_id or "", "") if r.object_type == "user" else ""
        link = None
        lid = r.object_id if r.object_type == "invite_link" else after.pop("invite_link", None)
        if lid and str(lid) in linkrows:
            lk = linkrows[str(lid)]
            link = {"made_by": people.get(lk.created_by, ""), "created_at": lk.created_at.isoformat()}
        if r.action == "membership.join":
            words = "Joined through invite link"
            b, a = "", ""
        if r.action in ("group.spare_order", "group.rules") and not refused:
            changed = [k for k in RULES if before.get(k) != after.get(k)]
            b, a = _rule_words(before, changed, people), _rule_words(after, changed, people)
        elif r.action == "group.default_limit":
            b, a = f"{before.get('defaultLimit')}%", f"{after.get('defaultLimit')}%"
        elif r.action == "invite_link.create":
            b = ""
            uses = after.get("max_uses")
            a = f"up to {uses} {'person' if uses == 1 else 'people'}" if uses else "no limit on people"
        elif r.action == "membership.join":
            pass
        elif refused:
            b, a = "", "Refused"
        else:
            for d in (before, after):
                for k in ("group_admin_of", "home_group", "ask_groups"):
                    d.pop(k, None)
            b, a = _words(before), _words(after)
        if refused:
            words = f"{words} (refused)"
        out.append(
            {
                "at": r.at.isoformat(),
                "actor": people.get(r.actor, r.actor if r.actor in ("config", "keyconnect") else ""),
                "source": r.source,
                "action": words,
                "subject": subject,
                "before": b,
                "after": a,
                "link": link,
                "outcome": "refused" if refused else "done",
            }
        )
    return out


# ------------------------------------------------------------------ spare-order preview (D9)

REASONS = {
    "own_account": "It is their own account",
    "not_shared": "Not shared with the group",
    "usage_unknown": "Usage unknown right now",
    "no_room": "At its limit for others",
    "token_expired": "Needs a new sign-in",
    "paused": "Paused",
}


async def _group_account_ids(session: AsyncSession, group_id: str) -> dict[str, Account]:
    q = select(Account).where(Account.group_id == group_id, Account.deployment_id.is_not(None))
    return {str(a.id): a for a in (await session.execute(q)).scalars()}


async def preview_options(session: AsyncSession, r: aioredis.Redis, group_id: str) -> dict[str, Any]:
    """Home members to preview for, and the models the group's shared accounts serve."""
    accts = await _group_account_ids(session, group_id)
    models: set[str] = set()
    for aid, a in accts.items():
        if a.sharing_enabled:
            found = await r.smembers(keys.account_models(account_id=aid))  # type: ignore[misc]
            models |= {m.decode() if isinstance(m, bytes) else m for m in found}
    people = [m for m in await members(session, group_id) if m["kind"] == "home"]
    shares: dict[str, list[str]] = {}
    for a in accts.values():
        if a.sharing_enabled and a.owner_id is not None:  # a group account is nobody's share (D24)
            shares.setdefault(a.owner_id, []).append(a.label)
    return {
        "people": [
            {"user_id": m["user_id"], "name": m["name"], "shares": sorted(shares.get(m["user_id"], []))} for m in people
        ],
        "models": sorted(models),
    }


async def preview(
    session: AsyncSession,
    r: aioredis.Redis,
    group_id: str,
    user_id: str,
    model: str,
    order: list[dict[str, Any]],
    now_ms: int,
) -> dict[str, Any]:
    """Which account `user_id`'s next new conversation would get from the spare tokens under `order` (not saved),
    with the ranked list and every sort key's value. Pure: `routing.explain` reserves, pins and records nothing."""
    if await store.home_group(session, user_id) != group_id:
        raise KeyConnectError(404, Code.NOT_FOUND, "Choose a member of your group")
    accts = await _group_account_ids(session, group_id)
    deps = {a.deployment_id for a in accts.values() if a.deployment_id}
    snap = await state.load(r, state.Caller(user_id, group_id, "one"), model, deps, "", "", now_ms)
    snap = dataclasses.replace(snap, queue=(routing.SPARE,), pin_account=None, spare_order=tuple(order))
    decision, trace = routing.explain(snap, model, deps, now_ms)
    people = {u.id: u.display_name for u in (await session.execute(select(User))).scalars()}

    def label(aid: str) -> dict[str, Any]:
        a = accts.get(aid)
        owner = people.get(a.owner_id, "") if a and a.owner_id else ""
        return {"label": a.label if a else "", "owner": owner, "owner_id": a.owner_id if a else None}

    ranked = []
    for t in trace:
        if t.get("item") != routing.SPARE:
            continue
        ranked.append(
            {
                **label(t["account_id"]),
                "ok": t["ok"],
                "picked": bool(t.get("picked")),
                "reason": None if t["ok"] else REASONS.get(t["reason"], "Not available right now"),
                "values": t.get("values"),
            }
        )
    shown = spare_order.preview(decision, trace, order, snap)  # the shared reading of the explain result
    skipped: dict[str, list[dict[str, Any]]] = {}
    for x in shown["skipped"]:
        skipped.setdefault(x["owner"], []).append(
            {"label": label(x["account_id"])["label"], "reason": REASONS.get(x["reason"], "Not available right now")}
        )
    tried_first = []
    for uid in spare_order.parts(order).pinned:
        shared = sorted(a.label for a in accts.values() if a.owner_id == uid and a.sharing_enabled)
        row: dict[str, Any] = {"user_id": uid, "name": people.get(uid, ""), "accounts": shared}
        if uid in shown["shares_nothing"]:
            row["note"] = "Shares no account, so this changes nothing"
        row["skipped"] = skipped.get(uid, [])
        tried_first.append(row)
    choice = decision.choice
    return {
        "choice": label(choice.account.account_id) if choice else None,
        "no_room": choice is None,
        "ranked": ranked,
        "tried_first": tried_first,
    }
