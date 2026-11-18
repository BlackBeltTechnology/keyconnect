"""Desktop class: live events (`text/event-stream`, contract in `keyconnect_plugin.events`). WP-sharing.

SSE with `Last-Event-ID` resume and a heartbeat comment every 30 s; events kept 14 days, an older resume
id gets `resync`. The stream re-checks the session every 5 minutes and closes on revoke, group move or
role change. With `?since=<id>` it answers once as JSON (the app's 60-second poll while SSE is down).
"""

import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from keyconnect_plugin.events import SSE_HEARTBEAT, SSE_HEARTBEAT_S, AppEvent, AppEventType, Channel
from pydantic import BaseModel
from sqlalchemy import select

from ...auth import AppUser, Principal, resolve
from ...db.models import Device
from ...errors import KeyConnectError
from ...sharing import notify, service

router = APIRouter()
log = logging.getLogger("keyconnect.sharing")
RECHECK_S = 300.0
TIMING = {"heartbeat_s": float(SSE_HEARTBEAT_S), "recheck_s": RECHECK_S}  # tests shorten these


class EventOut(BaseModel):
    id: int
    type: str  # keyconnect_plugin.events.AppEventType value
    data: dict[str, Any]


class EventPage(BaseModel):
    events: list[EventOut]
    resync: bool  # True: `since` is older than the kept events; reload all state


def _resume_id(raw: str | None) -> int | None:
    try:
        return max(0, int(raw)) if raw not in (None, "") else None
    except ValueError:
        return None


@router.get(
    "/api/app/events",
    response_model=EventPage,
    responses={200: {"content": {"text/event-stream": {}}, "description": "SSE stream, or JSON with ?since="}},
)
async def events(
    request: Request,
    who: AppUser,
    since: int | None = None,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse | EventPage:
    d = service.get()
    if since is not None:
        async with d.sessions() as s:
            resync = await notify.resync_needed(s, since)
            rows = await notify.since(s, who.user_id, since)
        return EventPage(events=[EventOut(id=r.id, type=r.type, data=r.payload) for r in rows], resync=resync)
    async with d.sessions() as s:
        resume = _resume_id(last_event_id)
        start = resume if resume is not None else await notify.latest_id(s)
        resync = resume is not None and await notify.resync_needed(s, resume)
        if resync:
            start = await notify.latest_id(s)
    return StreamingResponse(
        _stream(request, who, start, resync),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _still_valid(who: Principal) -> bool:
    """Same group, role and enabled; the desktop device (Keycloak session) not revoked."""
    try:
        now = await resolve(who.user_id, who.kind, who.session_id)
    except KeyConnectError:
        return False
    if (now.group_id, now.group_state, now.is_admin) != (who.group_id, who.group_state, who.is_admin):
        return False
    if who.session_id:
        async with service.get().sessions() as s:
            q = select(Device.revoked_at).where(Device.keycloak_session_id == who.session_id)
            row = (await s.execute(q)).first()
            if row is not None and row[0] is not None:
                return False
    return True


async def _stream(request: Request, who: Principal, after: int, resync: bool) -> AsyncIterator[str]:
    d = service.get()
    pubsub = d.redis.pubsub()
    await pubsub.subscribe(Channel.APP_EVENTS, Channel.SESSIONS)
    try:
        if resync:
            yield AppEvent(after, AppEventType.RESYNC, {}).to_sse()
        last_beat = last_check = time.monotonic()
        wake = True
        while True:
            if wake:
                async with d.sessions() as s:
                    rows = await notify.since(s, who.user_id, after)
                for r in rows:
                    after = r.id
                    yield AppEvent(r.id, AppEventType(r.type), r.payload).to_sse()
                    if r.type == AppEventType.SESSION_REVOKED:
                        return
                if rows:
                    last_beat = time.monotonic()
            now = time.monotonic()
            if now - last_check >= TIMING["recheck_s"]:
                last_check = now
                if not await _still_valid(who):
                    yield await _revoked(after)
                    return
            beat = now - last_beat >= TIMING["heartbeat_s"]
            if beat:
                last_beat = now
                yield SSE_HEARTBEAT
            if await request.is_disconnected():
                return
            wait = max(0.05, min(TIMING["heartbeat_s"] - (now - last_beat), TIMING["recheck_s"] - (now - last_check)))
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=min(wait, 1.0))
            wake = beat  # also read the outbox at each heartbeat, in case a wake-up was missed
            if msg is not None:
                data = _payload(msg)
                if data.get("user_id") != who.user_id:
                    continue
                if msg["channel"] in (Channel.SESSIONS, Channel.SESSIONS.encode()):
                    if not await _still_valid(who):
                        yield await _revoked(after)
                        return
                    continue
                wake = True
    finally:
        try:
            await pubsub.unsubscribe()
            await pubsub.aclose()
        except Exception:
            log.debug("pubsub close failed", exc_info=True)


async def _revoked(after: int) -> str:
    """Control frame; its id must pass the app's "id > last" check without hiding a later real event."""
    async with service.get().sessions() as s:
        latest = await notify.latest_id(s)
    return AppEvent(max(after, latest) + 1, AppEventType.SESSION_REVOKED, {}).to_sse()


def _payload(msg: dict[str, Any]) -> dict[str, Any]:
    raw = msg.get("data")
    try:
        data = json.loads(raw.decode() if isinstance(raw, bytes) else str(raw))
    except (ValueError, AttributeError):
        return {}
    return data if isinstance(data, dict) else {}
