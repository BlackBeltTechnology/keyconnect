"""Internal: Caddy `forward_auth` for `gateway.<domain>` and `kcadmin.<domain>` (litellm-admin, web-security).

Reads `X-Forwarded-Host`, `X-Forwarded-Uri`, `X-Forwarded-Method` and the host-scoped gate cookie. Answers
200 (Caddy copies `X-KeyConnect-User`), 302 to `/api/web/auth/gate/login` without a gate session, or 403
(not `keyconnect-admin`, seat beyond the first 5 on the gateway host: "LiteLLM admin seats are full",
blocked LiteLLM login paths). Re-checks role and session against the membership store on every request
and records the request in `gate_access_log`. WP-websec.
"""

from fastapi import APIRouter, Request

from ..errors import ERROR_RESPONSES, not_implemented

router = APIRouter(tags=["internal"], responses=ERROR_RESPONSES)


@router.get("/internal/authz", response_model=None)
def authz(request: Request) -> None:
    raise not_implemented()
