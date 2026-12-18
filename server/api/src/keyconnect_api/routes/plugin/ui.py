"""Plugin UI files (admin-plugin; design D7, D14): `/kc-plugin/` (the built Vite entry `<web dist>/kc-plugin/`) and
the admin site's front door `/kc-plugin/start`, on the LiteLLM admin host only (404 elsewhere, like the edge). The
plugin page may be framed only by the LiteLLM admin origin (`SecurityHeaders`, `PLUGIN_UI_PREFIX`); the gate in front
of the admin host already requires an admin session for every one of these paths.
"""

import os
import pathlib

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.staticfiles import StaticFiles

from ...errors import Code, KeyConnectError
from ...plugin import auth as pauth

router = APIRouter(include_in_schema=False)
START = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>KeyConnect admin</title><meta name="robots" content="noindex">
<script src="/kc-plugin/js/plugin-start.js"></script></head>
<body><noscript><a href="/ui/">Open the admin site</a></noscript></body></html>
"""


def _dist() -> pathlib.Path:
    return pathlib.Path(os.environ.get("KEYCONNECT_WEB_DIST", "/web")) / "kc-plugin"


def _not_found() -> KeyConnectError:
    return KeyConnectError(404, Code.NOT_FOUND, "Not found")


@router.get("/kc-plugin")
async def plugin_root(request: Request) -> RedirectResponse:
    pauth.admin_host(request)
    return RedirectResponse("/kc-plugin/", 308)


@router.get("/kc-plugin/start", response_class=HTMLResponse)
async def start(request: Request) -> HTMLResponse:
    """LiteLLM's ROOT_REDIRECT_URL target: first visit opens the KeyConnect workspace (D14)."""
    pauth.admin_host(request)
    return HTMLResponse(START, headers={"Cache-Control": "no-store"})


@router.get("/kc-plugin/{path:path}")
async def plugin_file(path: str, request: Request) -> FileResponse:
    pauth.admin_host(request)
    if path.startswith("api/"):
        raise _not_found()
    root = request.app.state.plugin_dist if hasattr(request.app.state, "plugin_dist") else _dist()
    full, stat = StaticFiles(directory=root, check_dir=False).lookup_path(path or "plugin.html")
    if stat is None or not os.path.isfile(full):
        raise _not_found()
    cache = "no-store" if full.endswith(".html") else "public, max-age=31536000, immutable"
    if not path.startswith(("js/index-", "js/app-", "js/ui-", "assets/")):
        cache = "no-cache"
    return FileResponse(full, headers={"Cache-Control": cache})
