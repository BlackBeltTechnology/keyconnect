"""Browser class: invitations and invite links (group-administration, web-security "Invite link routes", D4, D17).

- `/api/web/invites*`: the signed-in user's invitation cards, Join and No thanks.
- `/api/web/invite-links*` (admin side): list, create (shown once), revoke; a group admin for their home group, a
  realm admin for any group; `settings` = the realm maximum lifetime (realm admins).
- `/api/web/invite-links/{token}` (join side): the anonymous lookup, `hold` (a signed-out visitor: the token hash is
  kept server side behind the `__Host-kc-join` cookie, so the sign-in carries no return URL from the request), and
  `accept` (session + CSRF). Rate-limited per client IP and per user; every invalid state is the same 404; the
  token is never logged (`logscrub`) or stored.
"""

import secrets
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from ...auth import Principal, WebUser, web_csrf, web_principal
from ...db.models import Group
from ...errors import Code, KeyConnectError, forbidden
from ...groupadmin import invites, join, links, tokens
from ...identity import service
from ...identity.membership import Actor
from ...security import ratelimit, runtime, sessions
from ..common import StrictBody
from ..web_auth import clear_cookie, set_cookie
from .group import NOT_GROUP_ADMIN, SOURCE, _refused

router = APIRouter()

JOIN_COOKIE = "__Host-kc-join"
HOLD_TTL_S = 3600
LOGIN_URL = "/api/web/auth/login?return_to=/join"


async def _now() -> datetime:
    return datetime.fromtimestamp(await runtime.get().now(), UTC)


def _held_key(nonce: str) -> str:
    return f"kc:api:join:{nonce}"


# ------------------------------------------------------------------ my invitations


class InvitationCard(BaseModel):
    id: uuid.UUID
    group: dict[str, str]
    inviter: str
    home_group: str | None
    expires_at: str


class Joined(BaseModel):
    group: dict[str, str]
    membership: Literal["home", "ask_only"]


@router.get("/api/web/invites")
async def my_invites(who: WebUser) -> list[InvitationCard]:
    async with runtime.get().db() as db:
        return [InvitationCard.model_validate(i) for i in await invites.pending_for_user(db, who.user_id, await _now())]


@router.post("/api/web/invites/{invite_id}/accept", dependencies=[Depends(web_csrf)])
async def accept_invite(invite_id: uuid.UUID, who: WebUser) -> Joined:
    rt = runtime.get()
    await ratelimit.hit(rt, "joinuser", who.user_id)
    return Joined.model_validate(
        await join.accept_invite(service.membership(), rt.db, who.user_id, invite_id, await _now())
    )


@router.post("/api/web/invites/{invite_id}/decline", status_code=204, dependencies=[Depends(web_csrf)])
async def decline_invite(invite_id: uuid.UUID, who: WebUser) -> None:
    async with runtime.get().db() as db:
        await invites.decline(db, who.user_id, invite_id, await _now())
        await db.commit()


# ------------------------------------------------------------------ invite links: admin side


class MadeBy(BaseModel):
    user_id: str
    name: str
    former: bool


class LinkOut(BaseModel):
    id: uuid.UUID
    made_by: MadeBy
    created_at: str
    expires_at: str
    max_uses: int | None
    uses: int
    status: Literal["live", "revoked", "expired", "used_up"]


class Links(BaseModel):
    group: dict[str, str]
    max_days: int
    lifetimes: list[str]  # "Expires after" choices under the realm maximum
    uses: list[int | None]
    links: list[LinkOut]


class LinkCreate(StrictBody):
    """No role field: a link grants plain membership only (an extra field is refused with 422)."""

    lifetime: str
    max_uses: int | None = None
    group_id: str | None = None


class LinkCreated(BaseModel):
    link: LinkOut
    url: str  # shown once


class MaxDays(StrictBody):
    days: int


class MaxDaysOut(BaseModel):
    max_days: int
    lifetimes: list[str]


async def _link_scope(who: Principal, action: str, group_id: str | None) -> str:
    """Realm admin: any group (default their home group); group admin: their home group only; else 403."""
    if who.is_admin:
        gid = group_id or who.group_id
        if gid is None:
            raise KeyConnectError(400, Code.BAD_REQUEST, "Choose a group")
        return gid
    gid = who.require_group()
    if who.group_admin_of != gid or (group_id is not None and group_id != gid):
        await _refused(who, action, group_id or gid, NOT_GROUP_ADMIN)
        raise forbidden(NOT_GROUP_ADMIN)
    return gid


def _actor(who: Principal) -> Actor:
    return Actor(who.user_id, SOURCE if not who.is_admin else "web (admin)")


async def _links(gid: str) -> Links:
    async with runtime.get().db() as db:
        g = await db.get(Group, gid)
        if g is None or g.deleted_at is not None:
            raise KeyConnectError(404, Code.NOT_FOUND, "Group not found")
        max_days = await links.get_max_days(db)
        rows = await links.list_links(db, gid, await _now())
    return Links(
        group={"id": gid, "name": g.name},
        max_days=max_days,
        lifetimes=links.lifetimes_allowed(max_days),
        uses=[*links.USES, None],
        links=[LinkOut.model_validate(r) for r in rows],
    )


@router.get("/api/web/invite-links")
async def list_links(who: WebUser, group_id: str | None = None) -> Links:
    return await _links(await _link_scope(who, "invite_link.read", group_id))


@router.post("/api/web/invite-links", status_code=201, dependencies=[Depends(web_csrf)])
async def create_link(body: LinkCreate, who: WebUser) -> LinkCreated:
    gid = await _link_scope(who, "invite_link.create", body.group_id)
    rt = runtime.get()
    if not who.is_admin:
        await ratelimit.hit(rt, "ga_invite", who.user_id)
    now = await _now()
    async with rt.db() as db:
        link, url = await links.create_link(db, _actor(who), gid, body.lifetime, body.max_uses, now, rt.settings.origin)
        await db.commit()
        out = next(r for r in await links.list_links(db, gid, now) if r["id"] == link.id)
    return LinkCreated(link=LinkOut.model_validate(out), url=url)


@router.put("/api/web/invite-links/settings", dependencies=[Depends(web_csrf)])
async def set_max_days(body: MaxDays, who: WebUser) -> MaxDaysOut:
    """Realm admins: the longest invite link lifetime for the whole realm; live links keep their expiry."""
    if not who.is_admin:
        raise forbidden()
    async with runtime.get().db() as db:
        days = await links.set_max_days(db, Actor(who.user_id, "web (admin)"), body.days)
        await db.commit()
    return MaxDaysOut(max_days=days, lifetimes=links.lifetimes_allowed(days))


@router.delete("/api/web/invite-links/{link_id}", status_code=204, dependencies=[Depends(web_csrf)])
async def revoke_link(link_id: uuid.UUID, who: WebUser) -> None:
    rt = runtime.get()
    async with rt.db() as db:
        link = await links.get_link(db, link_id)
    if link is None:
        raise KeyConnectError(404, Code.NOT_FOUND, "Invite link not found")
    await _link_scope(who, "invite_link.revoke", link.group_id)
    if not who.is_admin:
        await ratelimit.hit(rt, "ga_write", who.user_id)
    async with rt.db() as db:
        link = await links.get_link(db, link_id)
        assert link is not None
        await links.revoke_link(db, _actor(who), link, await _now())
        await db.commit()


# ------------------------------------------------------------------ join side


class JoinInfo(BaseModel):
    group: str
    kind: Literal["link", "personal"]
    signed_in: bool
    already_member: bool | None = None
    email_matches: bool | None = None  # personal links only


class Held(BaseModel):
    login: str
    signup: str


async def _optional_user(request: Request) -> Principal | None:
    if not request.cookies.get(sessions.SESSION_COOKIE):
        return None
    try:
        return await web_principal(request)
    except KeyConnectError:
        return None


async def _info(request: Request, h: str) -> JoinInfo:
    rt = runtime.get()
    await ratelimit.hit(rt, "join", ratelimit.client_ip(request))
    who = await _optional_user(request)
    async with rt.db() as db:
        t = await join.target(db, h, await _now())
        if t is None:
            raise links.invalid()
        return JoinInfo.model_validate(await join.describe(db, t, who.user_id if who else None))


async def _held_hash(request: Request) -> str:
    nonce = request.cookies.get(JOIN_COOKIE) or ""
    h = await runtime.get().redis.get(_held_key(nonce)) if nonce else None
    if not h:
        raise links.invalid()
    return h if isinstance(h, str) else h.decode()


async def _accept(request: Request, who: Principal, h: str) -> Joined:
    rt = runtime.get()
    await ratelimit.hit(rt, "join", ratelimit.client_ip(request))
    await ratelimit.hit(rt, "joinuser", who.user_id)
    return Joined.model_validate(await join.accept_token(service.membership(), rt.db, who.user_id, h, await _now()))


@router.get("/api/web/invite-links/held")
async def held_info(request: Request) -> JoinInfo:
    """The join page after sign-in (`/join`, no token in the address): the link held for this browser."""
    return await _info(request, await _held_hash(request))


@router.post("/api/web/invite-links/held/accept", dependencies=[Depends(web_csrf)])
async def held_accept(request: Request, response: Response, who: WebUser) -> Joined:
    joined = await _accept(request, who, await _held_hash(request))
    await runtime.get().redis.delete(_held_key(request.cookies.get(JOIN_COOKIE, "")))
    clear_cookie(response, JOIN_COOKIE, "lax")
    return joined


@router.get("/api/web/invite-links/{token}")
async def link_info(request: Request, token: str) -> JoinInfo:
    """Anonymous lookup of a join link (invite link or personal link): the group name, or the generic 404."""
    return await _info(request, tokens.token_hash(token))


@router.post("/api/web/invite-links/{token}/hold")
async def hold(request: Request, response: Response, token: str) -> Held:
    """Signed out: keep the link for this browser (hash only, 1 hour) and sign in or sign up; the sign-in returns to
    the fixed `/join`, never to an address from the request."""
    h = tokens.token_hash(token)
    await _info(request, h)  # the same 404 for every invalid link
    nonce = secrets.token_urlsafe(24)
    await runtime.get().redis.set(_held_key(nonce), h, ex=HOLD_TTL_S)
    set_cookie(response, JOIN_COOKIE, nonce, HOLD_TTL_S, "lax")
    return Held(login=LOGIN_URL, signup=f"{LOGIN_URL}&create=1")


@router.post("/api/web/invite-links/{token}/accept", dependencies=[Depends(web_csrf)])
async def accept_link(request: Request, token: str, who: WebUser) -> Joined:
    return await _accept(request, who, tokens.token_hash(token))
