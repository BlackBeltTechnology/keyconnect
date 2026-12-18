"""Browser class: "My group" for group admins (group-administration, D2, D3, D5, D6, D9).

Scope first, from KeyConnect's records on every call (`auth.resolve`): the caller's `keyconnect-group-admin` role of
their home group. No home group: 403 "You need an invite..."; a member, or a request naming another group
(`group_id` in the query or body): 403, written to the audit as refused. Then the rate limit (`ga_invite`: new users
and invites; `ga_write`: other writes), then the change as a membership-service call or one audited row change.
Source "web (group admin)". Never a Keycloak call.
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ... import audit, mail
from ...auth import Principal, WebUser, web_csrf
from ...db.models import Group, GroupInvite, Membership, User
from ...errors import Code, KeyConnectError, forbidden
from ...groupadmin import invites, links, views
from ...identity import rules as sharing_rules
from ...identity import service
from ...identity.membership import Actor, rules_token
from ...security import ratelimit, runtime
from ..common import Group as GroupOut
from ..common import StrictBody

log = logging.getLogger("keyconnect.groupadmin")
router = APIRouter()

SOURCE = "web (group admin)"
NOT_GROUP_ADMIN = "Only a group admin of this group can do this"
HOME_MEMBER = "Only an admin can remove a home member"
HOME_CHANGE = "Only an admin can change a home group"


async def _now() -> datetime:
    return datetime.fromtimestamp(await runtime.get().now(), UTC)


async def _refused(who: Principal, action: str, group_id: str | None, reason: str) -> None:
    """A refused group-admin attempt is an audit row (admin-plugin "Refused attempt listed"), at most
    `GA_REFUSED_PER_HOUR` per user: more attempts are still refused, without a row (no audit flooding)."""
    try:
        await ratelimit.hit(runtime.get(), "ga_refused", who.user_id)
    except KeyConnectError:
        log.warning("refused-attempt audit rows capped for %s", who.user_id)
        return
    try:
        async with runtime.get().db() as db:
            audit.record(
                db,
                actor=who.user_id,
                action=action,
                source=SOURCE,
                group_id=group_id,
                after={"outcome": "refused", "reason": reason},
            )
            await db.commit()
    except Exception as e:  # the refusal stands without its audit row
        log.warning("refused-attempt audit not written: %s", e)


async def scope(who: Principal, action: str, named: str | None = None) -> str:
    """The group the caller administers (their home group), or 403."""
    gid = who.require_group()
    if who.group_admin_of != gid:
        await _refused(who, action, gid, NOT_GROUP_ADMIN)
        raise forbidden(NOT_GROUP_ADMIN)
    if named is not None and named != gid:
        await _refused(who, action, named, NOT_GROUP_ADMIN)
        raise forbidden(NOT_GROUP_ADMIN)
    return gid


async def _limit(who: Principal, bucket: str) -> None:
    await ratelimit.hit(runtime.get(), bucket, who.user_id)


def _actor(who: Principal) -> Actor:
    return Actor(who.user_id, SOURCE)


# ------------------------------------------------------------------ models


class GroupSettings(BaseModel):
    group: GroupOut
    rules: dict[str, Any]  # effective sharing rules (bounds read-only for the group admin)
    token: str  # compare token for PUT /api/web/group/settings
    default_order: list[dict[str, Any]]  # realm default spare order ("Reset to default")
    invite_link_max_days: int
    invite_link_lifetimes: list[str]  # "Expires after" choices under the maximum
    mail: bool  # False: personal join links are shown to the admin once


class SettingsUpdate(StrictBody):
    token: str
    defaultLimit: int | None = Field(default=None, ge=0, le=100)
    spareOrder: list[dict[str, Any]] | None = None
    group_id: str | None = None


class EmailBody(StrictBody):
    email: str = Field(min_length=3, max_length=320)
    group_id: str | None = None


class Member(BaseModel):
    user_id: str
    name: str
    email: str | None
    kind: Literal["home", "ask_only"]
    home_group: str | None
    role: Literal["realm_admin", "group_admin", "member"]
    status: str
    last_active_at: str | None


class MadeBy(BaseModel):
    user_id: str
    name: str
    former: bool  # "Made by a former group admin"


class InviteOut(BaseModel):
    id: uuid.UUID
    kind: Literal["ask_only", "email"]
    person: str
    home_group: str | None
    status: Literal["pending", "declined", "expired", "withdrawn"]
    sent_at: str
    expires_at: str
    invite_again_at: str | None
    made_by: MadeBy


class Members(BaseModel):
    members: list[Member]
    invites: list[InviteOut]


class LookupPerson(BaseModel):
    user_id: str
    name: str
    home_group: str


class Lookup(BaseModel):
    kind: Literal["new", "existing"]
    email: str
    person: LookupPerson | None = None


class EmailInvite(BaseModel):
    invite_id: uuid.UUID
    emailed: bool
    join_url: str | None  # only when mail is off: shown once, never stored readable


class AskOnlyInvite(BaseModel):
    invite_id: uuid.UUID


class PreviewBody(StrictBody):
    user_id: str
    model: str
    spareOrder: list[dict[str, Any]]
    group_id: str | None = None


# ------------------------------------------------------------------ settings


async def _settings(gid: str) -> GroupSettings:
    svc = service.membership()
    current = await svc.get_rules(gid)
    async with runtime.get().db() as db:
        g = await db.get(Group, gid)
        max_days = await links.get_max_days(db)
    return GroupSettings(
        group=GroupOut(id=gid, name=g.name if g else ""),
        rules=current,
        token=rules_token(current),
        default_order=sharing_rules.DEFAULTS["spareOrder"],
        invite_link_max_days=max_days,
        invite_link_lifetimes=links.lifetimes_allowed(max_days),
        mail=mail.configured(runtime.get().settings),
    )


@router.get("/api/web/group")
async def group_settings(who: WebUser, group_id: str | None = None) -> GroupSettings:
    return await _settings(await scope(who, "group.read", group_id))


@router.put("/api/web/group/settings", dependencies=[Depends(web_csrf)])
async def update_settings(body: SettingsUpdate, who: WebUser) -> GroupSettings:
    """Only `defaultLimit` and `spareOrder` (D6); everything else stays the realm admin's. Compare token: a save in
    between answers 409 "Changed by someone else, reload"."""
    gid = await scope(who, "group.rules", body.group_id)
    await _limit(who, "ga_write")
    svc = service.membership()
    current = await svc.get_rules(gid)
    changed: dict[str, Any] = {}
    if body.defaultLimit is not None and body.defaultLimit != current.get("defaultLimit"):
        changed["defaultLimit"] = body.defaultLimit
    if body.spareOrder is not None and body.spareOrder != current.get("spareOrder"):
        changed["spareOrder"] = body.spareOrder
    if changed:
        action = (
            "group.default_limit"
            if list(changed) == ["defaultLimit"]
            else "group.spare_order"
            if list(changed) == ["spareOrder"]
            else "group.rules"
        )
        await svc.set_rules(_actor(who), gid, {**current, **changed}, expected=body.token, action=action)
    elif rules_token(current) != body.token:
        raise KeyConnectError(409, Code.CONFLICT, "Changed by someone else, reload")
    return await _settings(gid)


@router.get("/api/web/group/preview-options")
async def preview_options(who: WebUser, group_id: str | None = None) -> dict[str, Any]:
    gid = await scope(who, "group.read", group_id)
    rt = runtime.get()
    async with rt.db() as db:
        return await views.preview_options(db, rt.redis, gid)


@router.post("/api/web/group/preview", dependencies=[Depends(web_csrf)])
async def preview(body: PreviewBody, who: WebUser) -> dict[str, Any]:
    """The editor's live preview (D9): nothing is saved, reserved or pinned. The order is validated like a save."""
    gid = await scope(who, "group.read", body.group_id)
    rules = await service.membership().get_rules(gid)
    error = sharing_rules.validate_order(rules.get("sortKeys"), body.spareOrder)
    if error is not None:
        raise KeyConnectError(400, Code.BAD_REQUEST, f"Invalid spare order: {error}")
    rt = runtime.get()
    async with rt.db() as db:
        return await views.preview(
            db, rt.redis, gid, body.user_id, body.model, body.spareOrder, int(await rt.now() * 1000)
        )


# ------------------------------------------------------------------ members and invites


@router.get("/api/web/group/members")
async def members(who: WebUser, group_id: str | None = None) -> Members:
    gid = await scope(who, "group.read", group_id)
    async with runtime.get().db() as db:
        return Members(
            members=[Member.model_validate(m) for m in await views.members(db, gid)],
            invites=[InviteOut.model_validate(i) for i in await invites.list_for_group(db, gid, await _now())],
        )


@router.post("/api/web/group/lookup", dependencies=[Depends(web_csrf)])
async def lookup(body: EmailBody, who: WebUser) -> Lookup:
    """ "Add person" step 1: new person (email invite) or existing user (ask-only invite). Audited (D5)."""
    gid = await scope(who, "group.lookup", body.group_id)
    await _limit(who, "ga_write")
    async with runtime.get().db() as db:
        found = await invites.lookup(db, gid, body.email, await _now())
        audit.record(
            db, actor=who.user_id, action="group.lookup", source=SOURCE, group_id=gid, after={"email": found["email"]}
        )
        await db.commit()
    return Lookup.model_validate(found)


@router.post("/api/web/group/people", status_code=201, dependencies=[Depends(web_csrf)])
async def add_person(body: EmailBody, who: WebUser) -> EmailInvite:
    """Email invite with a personal join link (D5): emailed when mail is configured, else returned once."""
    gid = await scope(who, "invite.email", body.group_id)
    await _limit(who, "ga_invite")
    rt = runtime.get()
    async with rt.db() as db:
        inv, url = await invites.invite_email(db, _actor(who), gid, body.email, await _now(), rt.settings.origin)
        g = await db.get(Group, gid)
        me = await db.get(User, who.user_id)
        await db.commit()
    group, name = (g.name if g else ""), (me.display_name if me else "A group admin")
    emailed = await mail.send(
        rt.settings,
        inv.invitee_email or "",
        f"{name} invited you to {group} on KeyConnect",
        f"{name} invited you to join {group} on KeyConnect.\n\nOpen this link and sign up (or sign in) with this "
        f"email address: {url}\n\nThe link works only for {inv.invitee_email} and expires on "
        f"{inv.expires_at:%Y-%m-%d}.\n",
    )
    return EmailInvite(invite_id=inv.id, emailed=emailed, join_url=None if emailed else url)


@router.post("/api/web/group/invites", status_code=201, dependencies=[Depends(web_csrf)])
async def invite(body: EmailBody, who: WebUser) -> AskOnlyInvite:
    """Ask-only invite of an existing user (exact email); they join only after they accept."""
    gid = await scope(who, "invite.create", body.group_id)
    await _limit(who, "ga_invite")
    async with runtime.get().db() as db:
        inv = await invites.invite_existing(db, _actor(who), gid, body.email, await _now())
        await db.commit()
    return AskOnlyInvite(invite_id=inv.id)


@router.delete("/api/web/group/invites/{invite_id}", status_code=204, dependencies=[Depends(web_csrf)])
async def withdraw(invite_id: uuid.UUID, who: WebUser, group_id: str | None = None) -> None:
    gid = await scope(who, "invite.withdraw", group_id)
    async with runtime.get().db() as db:
        inv = await db.get(GroupInvite, invite_id)
    if inv is not None and inv.group_id != gid:
        await _refused(who, "invite.withdraw", inv.group_id, NOT_GROUP_ADMIN)
        raise forbidden(NOT_GROUP_ADMIN)
    await _limit(who, "ga_write")
    async with runtime.get().db() as db:
        await invites.withdraw(db, _actor(who), gid, invite_id, await _now())
        await db.commit()


@router.delete("/api/web/group/members/{user_id}", status_code=204, dependencies=[Depends(web_csrf)])
async def remove_member(user_id: str, who: WebUser, group_id: str | None = None) -> None:
    """Ask-only members only; their gifts and asks with the group's members end (share-requests)."""
    gid = await scope(who, "membership.ask_only.remove", group_id)
    async with runtime.get().db() as db:
        row = await db.get(Membership, (user_id, gid))
    if row is None:
        raise KeyConnectError(404, Code.NOT_FOUND, "Not a member of your group")
    if row.kind == "home":
        await _refused(who, "membership.ask_only.remove", gid, HOME_MEMBER)
        raise forbidden(HOME_MEMBER)
    await _limit(who, "ga_write")
    await service.membership().remove_ask_only(_actor(who), user_id, gid)


@router.put("/api/web/group/members/{user_id}/home", dependencies=[Depends(web_csrf)])
async def change_home(user_id: str, who: WebUser) -> None:
    """Group admins never set, change or clear a home group (group-administration): always 403, audited."""
    gid = await scope(who, "membership.home")
    await _refused(who, "membership.home", gid, HOME_CHANGE)
    raise forbidden(HOME_CHANGE)


# ------------------------------------------------------------------ read-only pages


@router.get("/api/web/group/sharing")
async def sharing(who: WebUser, group_id: str | None = None) -> dict[str, Any]:
    gid = await scope(who, "group.read", group_id)
    async with runtime.get().db() as db:
        return await views.sharing(db, gid)


@router.get("/api/web/group/audit")
async def group_audit(
    who: WebUser,
    group_id: str | None = None,
    actor: str | None = None,
    action: str | None = None,
    since: datetime | None = None,
) -> list[dict[str, Any]]:
    gid = await scope(who, "group.read", group_id)
    async with runtime.get().db() as db:
        return await views.audit(db, gid, actor=actor, action=action, since=since)
