"""OIDC sign-in class (`/api/web/auth/*`, login-transaction cookie `__Host-kc-login`) and the Keycloak
back-channel logout (logout-token class). WP-websec.

The admin-gate login (`/api/web/auth/gate/*`, client `kc-gate`) is served on the admin hosts too: Caddy
routes it to keyconnect-api before `forward_auth`, and its cookie is scoped to the admin host.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from ..auth import web_csrf
from ..errors import ERROR_RESPONSES, not_implemented

router = APIRouter(tags=["web-auth"], responses=ERROR_RESPONSES)


class LogoutResult(BaseModel):
    end_session_url: str  # Keycloak RP-initiated logout; the browser navigates there


@router.get("/api/web/auth/login", response_class=RedirectResponse)
def login(return_to: str = "/metrics") -> RedirectResponse:
    """302 to Keycloak (Authorization Code + PKCE); `return_to` must be a same-site path."""
    raise not_implemented()


@router.get("/api/web/auth/callback", response_class=RedirectResponse)
def callback(state: str, code: str | None = None, error: str | None = None) -> RedirectResponse:
    """Checks the login transaction, sets the `__Host-` session cookie, 302 to `return_to`."""
    raise not_implemented()


@router.post("/api/web/auth/logout", dependencies=[Depends(web_csrf)])
def logout() -> LogoutResult:
    raise not_implemented()


@router.get("/api/web/auth/gate/login", response_class=RedirectResponse)
def gate_login(rd: str = "/") -> RedirectResponse:
    """Admin hosts: `max_age` 12 h and second-factor `acr` requested from Keycloak."""
    raise not_implemented()


@router.get("/api/web/auth/gate/callback", response_class=RedirectResponse)
def gate_callback(state: str, code: str | None = None, error: str | None = None) -> RedirectResponse:
    raise not_implemented()


@router.post("/api/keycloak/backchannel-logout", status_code=200, response_model=None)
def backchannel_logout(logout_token: Annotated[str, Form()]) -> None:
    """Accepts only a realm-signed logout token (iss, aud, alg) and ends the matching session."""
    raise not_implemented()
