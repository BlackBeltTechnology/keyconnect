"""Public routes (no credentials): health and server discovery. WP-websec."""

from fastapi import APIRouter
from pydantic import BaseModel

from .. import settings
from ..errors import ERROR_RESPONSES

router = APIRouter(tags=["public"], responses=ERROR_RESPONSES)

API_VERSION = "1.0"  # major.minor of the `/api/app/*` contract (desktop-client compatibility)
FEATURES = ["accounts", "sharing", "events", "notifications"]  # the app uses only listed features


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
