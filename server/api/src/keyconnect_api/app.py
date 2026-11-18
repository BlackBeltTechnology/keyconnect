"""FastAPI application factory."""

import os
import pathlib

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import __version__, errors, services
from .routes import ROUTERS


def create_app(web_dist: str | None = None) -> FastAPI:
    app = FastAPI(title="keyconnect-api", version=__version__, lifespan=services.lifespan)
    errors.install(app)
    for router in ROUTERS:
        app.include_router(router)

    dist = pathlib.Path(web_dist or os.environ.get("KEYCONNECT_WEB_DIST", "/web"))
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")

    return app


app = create_app()
