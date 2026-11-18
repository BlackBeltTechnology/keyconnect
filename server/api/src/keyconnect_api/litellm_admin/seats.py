"""LiteLLM admin seats (identity "Only admins are LiteLLM internal users", litellm-admin "At most 5 admins").

The first 5 enabled `keyconnect-admin` users by admin grant time get a LiteLLM `proxy_admin` user (id =
Keycloak subject, as LiteLLM's SSO uses it). Removals run before creations and a creation happens only
while the live LiteLLM user count is below 5, so the count never exceeds 5 and the next admin is seated
only after the old user's delete is confirmed (gap answer G40). `seated()` is the gate's check.
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import User
from .client import LiteLLM, LiteLLMError

MAX_SEATS = 5
log = logging.getLogger("keyconnect.litellm_admin")


def pick(admins: list[User]) -> list[str]:
    ordered = sorted(
        (u for u in admins if u.enabled and u.is_admin and u.admin_granted_at), key=lambda u: (u.admin_granted_at, u.id)
    )
    return [u.id for u in ordered[:MAX_SEATS]]


async def seated(session: AsyncSession, user_id: str) -> bool:
    u = await session.get(User, user_id)
    return bool(u and u.is_admin and u.enabled and u.litellm_user_id)


async def sync_seats(session: AsyncSession, ll: LiteLLM) -> list[str]:
    """Make LiteLLM's users equal the seated admins; returns the seated ids. Caller commits."""
    users = {u.id: u for u in (await session.execute(select(User))).scalars()}
    want = pick(list(users.values()))
    live = {u["user_id"] for u in await ll.list_users() if u.get("user_id")}
    for uid in sorted(live - set(want)):
        if uid not in users:
            log.warning("LiteLLM user %s is not a KeyConnect user; left for reconcile", uid)
            continue
        try:
            await ll.delete_user(session, uid)
            live.discard(uid)
            users[uid].litellm_user_id = None
            audit.record(
                session,
                actor="keyconnect",
                action="admin_seat.remove",
                source="sync",
                object_type="user",
                object_id=uid,
            )
        except LiteLLMError as e:
            log.error("could not remove LiteLLM user %s: %s", uid, e)
    for uid in want:
        u = users[uid]
        if uid in live:
            u.litellm_user_id = uid
            continue
        if len(live) >= MAX_SEATS:
            break  # a removal is still pending; seat on the next sync
        await ll.new_user(session, uid, {"user_role": "proxy_admin", "user_email": u.email, "auto_create_key": False})
        live.add(uid)
        u.litellm_user_id = uid
        audit.record(
            session, actor="keyconnect", action="admin_seat.add", source="sync", object_type="user", object_id=uid
        )
    for u in users.values():
        if u.is_admin and u.enabled and u.id not in want:
            log.warning("admin %s gets no LiteLLM seat: LiteLLM admin seats are full", u.id)
    return want
