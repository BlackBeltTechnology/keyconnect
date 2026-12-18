"""Plugin class `/kc-plugin/api/*` (web-security route classes; admin-plugin): the KeyConnect plugin's backend on the
LiteLLM admin host only. Auth: gate session + plugin session from `plugin-auth` (+ CSRF on writes), see
`keyconnect_api.plugin.auth`. Every write goes through an audited service call with source "LiteLLM plugin".
"""

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from ... import __version__
from ...errors import ERROR_RESPONSES
from ...plugin import auth as pauth
from ..common import StrictBody
from . import accounts, groups, models, ops, people, ui

PREFIX = "/kc-plugin/api"
router = APIRouter(prefix=PREFIX, tags=["plugin"], responses=ERROR_RESPONSES)

MANIFEST = {
    "name": pauth.PLUGIN,
    "display_name": "KeyConnect",
    "version": __version__,
    "description": "KeyConnect groups, people, accounts and operations for realm admins.",
}


@router.get("/plugin-manifest")
async def plugin_manifest(request: Request) -> dict:
    """LiteLLM's plugin contract (`GET /api/plugin-manifest`); served on the LiteLLM admin host only."""
    pauth.admin_host(request)
    return MANIFEST


class ClaimBody(StrictBody):
    session_claim: str


class PluginMe(BaseModel):
    user_id: str
    name: str
    csrf: str | None = None
    web_origin: str | None = None  # the web client (Usage link: its metrics with scope "All groups")


@router.post("/plugin-auth", response_model=PluginMe)
async def plugin_auth(body: ClaimBody, request: Request, response: Response) -> PluginMe:
    """Exchange LiteLLM's 30-second claim for a plugin session (D8). The CSRF token is in the body only."""
    from ...security import runtime

    user_id, name, token, ttl = await pauth.exchange(request, body.session_claim[:4096])
    response.set_cookie(
        pauth.COOKIE, token, max_age=ttl, path=pauth.COOKIE_PATH, secure=True, httponly=True, samesite="strict"
    )
    return PluginMe(user_id=user_id, name=name, csrf=pauth.csrf_for(runtime.get(), token))


@router.get("/me", response_model=PluginMe)
async def me(who: pauth.Admin) -> PluginMe:
    from ...security import runtime

    return PluginMe(user_id=who.user_id, name=who.name, web_origin=runtime.get().settings.origin)


for module in (groups, people, accounts, models, ops):
    router.include_router(module.router)
ui_router = ui.router  # mounted after `router` (its catch-all must not shadow the API)
