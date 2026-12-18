"""Plugin Groups page APIs (admin-plugin "Groups page", "Clamp preview before saving lower bounds", "Realm admin does
not edit the order", "Appoint group admins from the plugin", "Invite link maximum"; tasks 6.2, 8.7, 8.13).

Every write is a membership-service call (or stream A's invite-link call) with source "LiteLLM plugin". Rules writes
carry a compare token (hash of the stored rules, design D6): a save over someone else's change gets 409.
"""

import hashlib
import importlib
import json
import uuid
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db.models import Account, Group, GroupSharingRules, Membership, Role, User
from ...errors import Code, KeyConnectError
from ...identity import rules as sharing_rules
from ...identity import service as identity_service
from ...identity import store
from ...identity.membership import Actor
from ...plugin import auth as pauth
from ...security import runtime
from ...sharing import clamp
from ..common import StrictBody

router = APIRouter()
SOURCE = "LiteLLM plugin"
MAX_DAYS = (1, 7, 14, 30)
# Sort key names as the pages show them (mock `rank.js` KEY_INFO; `owner` = "Try first", design D15).
KEY_LABELS = {
    "reset": "Resets first",
    "headroom": "Most room left",
    "planType": "Plan type",
    "provider": "Provider",
    "capacity": "Biggest plan",
    "owner": "Try first",
}
RULE_MESSAGES = {
    "highestLimit": "Use a multiple of 5 between 10 and 100",
    "defaultLimit": "Use a multiple of 5 between 10 and the highest share",
    "biggestGift": "Use a multiple of 5 between 5 and the highest share",
    "leftoverMargin": "Use a multiple of 5 between 0 and 50",
    "askExpiryDays": "Use a whole number of days between 1 and 30",
    "providerHighestLimit": "Use a multiple of 5 between 10 and the highest share",
}


def actor(who: pauth.PluginAdmin) -> Actor:
    return Actor(who.user_id, SOURCE)


def _bad(message: str, status: int = 400) -> KeyConnectError:
    return KeyConnectError(status, Code.BAD_REQUEST, message)


def _conflict(message: str) -> KeyConnectError:
    return KeyConnectError(409, Code.CONFLICT, message)


def _links() -> ModuleType:
    """Stream A's invite links (`groupadmin.links`); looked up at call time."""
    return importlib.import_module("keyconnect_api.groupadmin.links")


async def _now() -> datetime:
    return datetime.fromtimestamp(await runtime.get().now(), UTC)


def token_of(rules: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(rules, sort_keys=True).encode()).hexdigest()[:32]


async def _live_group(session: AsyncSession, group_id: str) -> Group:
    g = await session.get(Group, group_id)
    if g is None or g.deleted_at is not None:
        raise KeyConnectError(404, Code.NOT_FOUND, "Group not found")
    return g


async def stored_rules(session: AsyncSession, group_id: str) -> dict[str, Any]:
    row = await session.get(GroupSharingRules, group_id, populate_existing=True)
    return dict(row.rules) if row is not None and row.valid else dict(sharing_rules.DEFAULTS)


def friendly(error: str) -> str:
    """rules.validate's reason in the page's words."""
    if "spareOrder uses" in error:
        key = error.split("spareOrder uses ", 1)[1].split(",", 1)[0]
        label = KEY_LABELS.get(key, key)
        return f"The group's current order uses {label}. Keep it allowed, or reset the order to the default."
    for field, message in RULE_MESSAGES.items():
        if error.startswith(field):
            return message
    return error[:1].upper() + error[1:]


def checked(rules: dict[str, Any]) -> dict[str, Any]:
    parsed = sharing_rules.parse(json.dumps(rules), None)
    if parsed.error is not None:
        raise _bad(friendly(parsed.error))
    return parsed.rules


# ---------------------------------------------------------------- list
class GroupRow(BaseModel):
    id: str
    name: str
    members: int
    ask_only: int
    admins: list[str]
    rules: dict[str, Any]
    token: str
    order_is_default: bool


@router.get("/groups", response_model=list[GroupRow])
async def list_groups(who: pauth.Admin) -> list[GroupRow]:
    async with runtime.get().db() as session:
        groups = (await session.execute(select(Group).where(Group.deleted_at.is_(None)).order_by(Group.name))).scalars()
        counts: dict[tuple[str, str], int] = {
            (g, k): n
            for g, k, n in (
                await session.execute(
                    select(Membership.group_id, Membership.kind, func.count())
                    .join(User, User.id == Membership.user_id)
                    .group_by(Membership.group_id, Membership.kind)
                )
            ).all()
        }
        admins: dict[str, list[str]] = {}
        for uid, gid in (
            await session.execute(select(Role.user_id, Role.group_id).where(Role.role == store.GROUP_ADMIN))
        ).all():
            if gid is not None:  # a group admin role always has its group (DB check)
                admins.setdefault(gid, []).append(uid)
        out = []
        for g in list(groups):
            r = await stored_rules(session, g.id)
            out.append(
                GroupRow(
                    id=g.id,
                    name=g.name,
                    members=counts.get((g.id, "home"), 0),
                    ask_only=counts.get((g.id, "ask_only"), 0),
                    admins=sorted(admins.get(g.id, [])),
                    rules=r,
                    token=token_of(r),
                    order_is_default=r.get("spareOrder") == sharing_rules.DEFAULTS["spareOrder"],
                )
            )
    return out


# ---------------------------------------------------------------- create, rename, delete (D21)
class GroupName(StrictBody):
    name: str


class NewGroup(GroupName):
    make_home: bool = False  # first run: the first group becomes the realm admin's home group


class GroupRef(BaseModel):
    id: str
    name: str


@router.post("/groups", response_model=GroupRef)
async def create_group(body: NewGroup, who: pauth.Writer) -> GroupRef:
    svc = identity_service.membership()
    gid = await svc.create_group(actor(who), body.name)
    if body.make_home and who.principal.group_id is None:  # admin-plugin "First run creates the first group"
        await svc.set_home(actor(who), who.user_id, gid)
    return GroupRef(id=gid, name=" ".join(body.name.split()))


@router.patch("/groups/{group_id}", response_model=GroupRef)
async def rename_group(group_id: str, body: GroupName, who: pauth.Writer) -> GroupRef:
    await identity_service.membership().rename_group(actor(who), group_id, body.name)
    return GroupRef(id=group_id, name=" ".join(body.name.split()))


class Impact(BaseModel):
    members: int
    ask_only: int
    accounts: int


@router.get("/groups/{group_id}/impact", response_model=Impact)
async def group_impact(group_id: str, who: pauth.Admin) -> Impact:
    """What deleting the group touches, for the confirmation (scenario "Group deleted")."""
    async with runtime.get().db() as session:
        await _live_group(session, group_id)
        kinds = dict(
            (
                await session.execute(
                    select(Membership.kind, func.count())
                    .where(Membership.group_id == group_id)
                    .group_by(Membership.kind)
                )
            ).all()
        )
        accounts = await session.scalar(
            select(func.count())
            .select_from(Account)
            .where(Account.group_id == group_id, Account.status.not_in(("disconnected", "removed")))
        )
    return Impact(members=kinds.get("home", 0), ask_only=kinds.get("ask_only", 0), accounts=accounts or 0)


@router.delete("/groups/{group_id}")
async def delete_group(group_id: str, who: pauth.Writer) -> dict:
    affected = await identity_service.membership().delete_group(actor(who), group_id)
    return {"ok": True, "affected": len(affected)}


# ---------------------------------------------------------------- sharing rules
class RulesWrite(StrictBody):
    rules: dict[str, Any]
    token: str


class RulesPreview(StrictBody):
    rules: dict[str, Any]


class Preview(BaseModel):
    clamps: list[str]


async def _clamp_lines(session: AsyncSession, group_id: str, rules: dict[str, Any]) -> list[str]:
    from ...sharing import store as sharing_store

    lines = []
    for p in await clamp.plan_clamps(session, group_id, rules):
        a = p.account
        owner = await sharing_store.name(session, a.owner_id) if a.owner_id else "Shared"
        if p.result.limit_pct is not None:
            lines.append(f"{owner}'s {a.label} limit {a.limit_pct}% to {p.result.limit_pct}%")
        for g in p.live:
            if g.id in p.result.gifts:
                new = p.result.gifts[g.id]
                receiver = await sharing_store.name(session, g.receiver_id)
                what = "ends" if new <= 0 else f"{g.amount.normalize()} to {new.normalize()}"
                lines.append(f"{owner}'s gift to {receiver} on {a.label} {what}")
    return lines


@router.post("/groups/{group_id}/rules/preview", response_model=Preview)
async def preview_rules(group_id: str, body: RulesPreview, who: pauth.Admin) -> Preview:
    """The clamp the save would apply (D10: the same plan as `apply_bounds`)."""
    rules = checked(body.rules)
    async with runtime.get().db() as session:
        await _live_group(session, group_id)
        return Preview(clamps=await _clamp_lines(session, group_id, rules))


async def _write_rules(who: pauth.PluginAdmin, group_id: str, rules: dict[str, Any], token: str) -> dict[str, Any]:
    async with runtime.get().db() as session:
        await _live_group(session, group_id)
        if token_of(await stored_rules(session, group_id)) != token:
            raise _conflict("Changed by someone else, reload")
    return await identity_service.membership().set_rules(actor(who), group_id, rules)


@router.put("/groups/{group_id}/rules")
async def save_rules(group_id: str, body: RulesWrite, who: pauth.Writer) -> dict:
    rules = checked(body.rules)
    saved = await _write_rules(who, group_id, rules, body.token)
    return {"rules": saved, "token": token_of(saved)}


class OrderReset(StrictBody):
    token: str


@router.post("/groups/{group_id}/order/reset")
async def reset_order(group_id: str, body: OrderReset, who: pauth.Writer) -> dict:
    """ "Reset the group's order to the default" (the realm admin never edits the order itself, D16)."""
    async with runtime.get().db() as session:
        current = await stored_rules(session, group_id)
    rules = {**current, "spareOrder": sharing_rules.DEFAULTS["spareOrder"]}
    saved = await _write_rules(who, group_id, checked(rules), body.token)
    return {"rules": saved, "token": token_of(saved)}


# ---------------------------------------------------------------- group admins
class Appoint(StrictBody):
    user_id: str


@router.post("/groups/{group_id}/admins")
async def appoint(group_id: str, body: Appoint, who: pauth.Writer) -> dict:
    async with runtime.get().db() as session:
        await _live_group(session, group_id)
        u = await session.get(User, body.user_id)
        if u is None:
            raise KeyConnectError(404, Code.NOT_FOUND, "Person not found")
        home = await store.home_group(session, body.user_id)
        if home != group_id:
            g = await session.get(Group, home) if home else None
            raise _conflict(
                f"{u.display_name}'s home group is {g.name}" if g else f"{u.display_name} has no home group"
            )
    await identity_service.membership().grant(actor(who), body.user_id, store.GROUP_ADMIN)
    return {"ok": True}


@router.delete("/groups/{group_id}/admins/{user_id}")
async def remove_admin(group_id: str, user_id: str, who: pauth.Writer) -> dict:
    async with runtime.get().db() as session:
        role = await session.get(Role, (user_id, store.GROUP_ADMIN))
        if role is None or role.group_id != group_id:
            raise KeyConnectError(404, Code.NOT_FOUND, "Not a group admin of this group")
    await identity_service.membership().remove_role(actor(who), user_id, store.GROUP_ADMIN)
    return {"ok": True}


# ---------------------------------------------------------------- invite links (stream A storage, D17)
class NewLink(StrictBody):
    lifetime: str
    max_uses: int | None = None


@router.get("/groups/{group_id}/links")
async def list_links(group_id: str, who: pauth.Admin) -> list[dict]:
    async with runtime.get().db() as session:
        await _live_group(session, group_id)
        return list(await _links().list_links(session, group_id, await _now()))


@router.post("/groups/{group_id}/links")
async def create_link(group_id: str, body: NewLink, who: pauth.Writer) -> dict:
    """An invite link for any group, shown once (admin-plugin "Invite link from People")."""
    rt = runtime.get()
    async with rt.db() as session:
        await _live_group(session, group_id)
        link, url = await _links().create_link(
            session, actor(who), group_id, body.lifetime, body.max_uses, await _now(), rt.settings.origin
        )
        await session.commit()
    return {"id": str(link.id), "url": url}


@router.delete("/links/{link_id}")
async def revoke_link(link_id: uuid.UUID, who: pauth.Writer) -> dict:
    """Realm admins revoke links of every group."""
    async with runtime.get().db() as session:
        link = await _links().get_link(session, link_id)
        if link is None:
            raise KeyConnectError(404, Code.NOT_FOUND, "Invite link not found")
        await _links().revoke_link(session, actor(who), link, await _now())
        await session.commit()
    return {"ok": True}


class MaxDays(StrictBody):
    days: int


@router.get("/invite-link-max")
async def get_invite_link_max(who: pauth.Admin) -> dict:
    async with runtime.get().db() as session:
        days = await _links().get_max_days(session)
    return {"days": days, "lifetimes": _links().lifetimes_allowed(days)}


@router.put("/invite-link-max")
async def set_invite_link_max(body: MaxDays, who: pauth.Writer) -> dict:
    """Realm-wide invite link maximum, saved at once (admin-plugin "Invite link maximum"); live links unchanged."""
    if body.days not in MAX_DAYS:
        raise _bad("Choose 1, 7, 14 or 30 days", 422)
    async with runtime.get().db() as session:
        days = await _links().set_max_days(session, actor(who), body.days)
        await session.commit()
    return {"days": days, "lifetimes": _links().lifetimes_allowed(days)}
