"""Desktop class: live events (`text/event-stream`, contract in `keyconnect_plugin.events`). WP-sharing.

SSE with `Last-Event-ID` resume and a heartbeat comment every 30 s; events kept 14 days, an older resume
id gets `resync`. The stream re-checks the session every 5 minutes and closes on revoke, group move or
role change. With `?since=<id>` it answers once as JSON (the app's 60-second poll while SSE is down).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Header
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ...auth import AppUser
from ...errors import not_implemented

router = APIRouter()


class EventOut(BaseModel):
    id: int
    type: str  # keyconnect_plugin.events.AppEventType value
    data: dict[str, Any]


class EventPage(BaseModel):
    events: list[EventOut]
    resync: bool  # True: `since` is older than the kept events; reload all state


@router.get(
    "/api/app/events",
    response_model=EventPage,
    responses={200: {"content": {"text/event-stream": {}}, "description": "SSE stream, or JSON with ?since="}},
)
def events(
    who: AppUser,
    since: int | None = None,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse | EventPage:
    raise not_implemented()
