"""Public routes (no credentials): health and server discovery. WP-websec."""

from fastapi import APIRouter
from pydantic import BaseModel

from ..errors import ERROR_RESPONSES, not_implemented

router = APIRouter(tags=["public"], responses=ERROR_RESPONSES)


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
    raise not_implemented()
