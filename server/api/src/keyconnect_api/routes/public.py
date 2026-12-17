"""Public routes (no credentials): health, server discovery and the edge stream check. WP-websec."""

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import settings
from ..errors import ERROR_RESPONSES
from ..security import ratelimit, runtime

router = APIRouter(tags=["public"], responses=ERROR_RESPONSES)

API_VERSION = "1.0"  # major.minor of the `/api/app/*` contract (desktop-client compatibility)
FEATURES = ["accounts", "sharing", "events", "notifications"]  # the app uses only listed features
STREAM_CHECK = {"interval_s": 2.0, "count": 10}  # a comment every 2 s for 20 s; tests shorten the interval
STREAM_CHECK_COMMENT = ": keyconnect stream-check\n\n"


class Health(BaseModel):
    status: str


class PublicConfig(BaseModel):
    """Read by the desktop app before sign-in; it accepts it only if `issuer` is https://<same host>/auth/..."""

    issuer: str
    web_client_id: str
    desktop_client_id: str
    api_version: str  # major.minor, also sent as `X-KeyConnect-API` on every response
    min_app_version: str
    features: list[str]
    update_manifest_url: str


@router.get("/healthz")
def healthz() -> Health:
    """Liveness; never depends on LiteLLM."""
    return Health(status="ok")


@router.get("/api/public/config")
def public_config() -> PublicConfig:
    s = settings.load()
    return PublicConfig(
        issuer=f"{s.origin}/auth/realms/{s.keycloak_realm}",
        web_client_id=s.web_client_id,
        desktop_client_id=s.desktop_client_id,
        api_version=API_VERSION,
        min_app_version=s.min_app_version,
        features=FEATURES,
        update_manifest_url=f"{s.origin}/updates/latest.json",
    )


@router.get(
    "/api/public/stream-check",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "SSE comments only, then the end"}},
)
async def stream_check(request: Request) -> StreamingResponse:
    """Edge check without a token (spec edge-route-contract): comments only, sent and passed on like
    `/api/app/events`; a buffering proxy delays the first one. 6 per minute per client address."""
    await ratelimit.hit(runtime.get(), "streamcheck", ratelimit.client_ip(request))
    return StreamingResponse(
        _comments(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


async def _comments() -> AsyncIterator[str]:
    for _ in range(int(STREAM_CHECK["count"])):
        yield STREAM_CHECK_COMMENT
        await asyncio.sleep(STREAM_CHECK["interval_s"])
