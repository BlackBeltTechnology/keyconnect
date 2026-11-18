"""Who is calling: one FastAPI dependency per route class (web-security), frozen signatures (wave 0).

Identity comes from the validated session, bearer token or API key; group and admin role ALWAYS from
the synced membership store (identity), never from token claims or request input. Handlers depend on
these and nothing else (API keys: `keyauth.api_key_principal`, WP-gateway). Until WP-websec implements
them they answer 501; tests use `app.dependency_overrides[web_principal] = lambda: Principal(...)`.
"""

from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, Request

from .errors import group_required, not_implemented

GroupState = Literal["one", "none", "many"]
PrincipalKind = Literal["web", "app", "gate", "api_key"]


@dataclass(frozen=True)
class Principal:
    user_id: str
    group_id: str | None  # set only when group_state == "one"
    group_state: GroupState
    is_admin: bool
    kind: PrincipalKind
    session_id: str | None = None  # web/gate session id hash, desktop Keycloak session id
    key_hash: str | None = None  # api_key only: LiteLLM hashed token

    def require_group(self) -> str:
        """Group-scoped routes: 403 "Your account needs exactly one group" unless exactly one group."""
        if self.group_state != "one" or not self.group_id:
            raise group_required()
        return self.group_id


async def web_principal(request: Request) -> Principal:
    """`/api/web/*`: `__Host-` session cookie (idle 8 h, absolute 30 d), single-flight refresh. WP-websec."""
    raise not_implemented()


async def web_csrf(request: Request) -> None:
    """State-changing `/api/web/*` calls: `X-CSRF-Token` must match the session. WP-websec."""
    raise not_implemented()


async def app_principal(request: Request) -> Principal:
    """`/api/app/*`: Keycloak bearer with `azp` = desktop client; `X-KeyConnect-App` below
    `minAppVersion`, missing or malformed -> 426 `keyconnect_app_update_required`. WP-websec."""
    raise not_implemented()



WebUser = Annotated[Principal, Depends(web_principal)]
AppUser = Annotated[Principal, Depends(app_principal)]
