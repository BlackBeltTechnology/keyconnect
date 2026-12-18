"""FastAPI application factory: routers, error envelope, hardening headers, CORS and the web client.

The web client uses history routing: a GET for a page path (no file extension, not an API or service prefix)
that is not a static file answers `index.html`; the client renders "Page not found" for unknown pages and
sends a signed-out user to the Keycloak login. API prefixes never fall back, so they keep their 404.
"""

import os
import pathlib
import re

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.types import Scope

from . import __version__, errors, services, settings
from .routes import ROUTERS
from .routes.public import API_VERSION
from .security import logscrub, ratelimit
from .security.headers import SecurityHeaders
from .security.requestguard import RequestGuard

_NOT_PAGES = re.compile(r"^/(api|v1|internal|updates|downloads|auth|kc-plugin)(/|$)")


def is_page(path: str) -> bool:
    return not _NOT_PAGES.match(path) and "." not in path.rsplit("/", 1)[-1]


class WebClient(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as e:
            if e.status_code == 404 and scope["method"] in ("GET", "HEAD") and is_page(scope["path"]):
                return await super().get_response("index.html", scope)
            raise


def create_app(web_dist: str | None = None) -> FastAPI:
    s = settings.load()
    logscrub.install()
    app = FastAPI(title="keyconnect-api", version=__version__, lifespan=services.lifespan)
    errors.install(app)
    for router in ROUTERS:
        app.include_router(router)

    dist = pathlib.Path(web_dist or os.environ.get("KEYCONNECT_WEB_DIST", "/web"))
    app.state.plugin_dist = dist / "kc-plugin"
    if (dist / "index.html").is_file():
        app.mount("/", WebClient(directory=dist, html=True), name="web")

    app.add_middleware(RequestGuard)  # innermost: body caps, API key before the body (client IP already set)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[s.origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )
    app.add_middleware(
        SecurityHeaders,
        hsts_preload=s.hsts_preload,
        api_version=API_VERSION,
        plugin_frame_origin=s.origin_for(s.admin_hosts[0]),
    )
    app.add_middleware(ratelimit.ClientIP)  # outermost: logs and limits see the client from Caddy
    return app


app = create_app()
