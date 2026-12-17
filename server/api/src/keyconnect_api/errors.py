"""Error envelope for every keyconnect-api refusal (frozen in wave 0).

Body: OpenAI shape `{"error": {"type": "keyconnect_<code>", "message": ..., "code": <status>}}`, or Anthropic
shape `{"type": "error", "error": {"type": ..., "message": ...}}` when the request carries `anthropic-version`.
Every refusal carries `x-keyconnect-origin: gateway` (spike 2.9: KeyConnect refusals never cool an account
down). Messages are user-facing plain words (no internal tooling names, no em dashes).
"""

from enum import StrEnum

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

ORIGIN_HEADER = "x-keyconnect-origin"


class Code(StrEnum):
    BAD_REQUEST = "keyconnect_bad_request"  # 400
    UNAUTHENTICATED = "keyconnect_unauthenticated"  # 401
    INVALID_SIGNATURE = "keyconnect_invalid_signature"  # 401 (keycloak events, logout token)
    FORBIDDEN = "keyconnect_forbidden"  # 403
    GROUP_REQUIRED = "keyconnect_group_required"  # 403 "You need an invite to join KeyConnect. ..." (no home group)
    SUSPENDED = "keyconnect_suspended"  # 403 "Your access is suspended"
    CSRF = "keyconnect_csrf"  # 403
    ADMIN_SEATS_FULL = "keyconnect_admin_seats_full"  # 403 "LiteLLM admin seats are full"
    NOT_FOUND = "keyconnect_not_found"  # 404
    MODEL_NOT_AVAILABLE = "keyconnect_model_not_available"  # 404
    MODEL_AMBIGUOUS = "keyconnect_model_ambiguous"  # 404, message lists the prefixed candidates
    CONFLICT = "keyconnect_conflict"  # 409 (e.g. room left to give changed)
    APP_UPDATE_REQUIRED = "keyconnect_app_update_required"  # 426
    RATE_LIMITED = "keyconnect_rate_limited"  # 429 + Retry-After
    NO_ROOM = "keyconnect_no_room"  # 429 + Retry-After
    TOO_LARGE = "keyconnect_request_too_large"  # 413 (body over the route's cap)
    NOT_IMPLEMENTED = "keyconnect_not_implemented"  # 501 (wave-0 stubs)
    EMPTY_OUTPUT = "keyconnect_empty_output"  # 502 (plugin output guard)
    UNAVAILABLE = "keyconnect_unavailable"  # 503 retryable (e.g. session refresh lock)
    ROUTING_UNAVAILABLE = "keyconnect_routing_unavailable"  # 503 (plugin)


class KeyConnectError(Exception):
    def __init__(
        self,
        status: int,
        code: Code,
        message: str,
        headers: dict[str, str] | None = None,
        extra: dict | None = None,
    ):
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, headers or {}
        self.extra = extra or {}  # additional fields inside `error` (e.g. 426 update info)


def body(code: Code, message: str, status: int, anthropic: bool = False, extra: dict | None = None) -> dict:
    if anthropic:
        return {"type": "error", "error": {"type": code.value, "message": message, **(extra or {})}}
    return {"error": {"type": code.value, "message": message, "code": status, **(extra or {})}}


def not_implemented() -> KeyConnectError:
    return KeyConnectError(501, Code.NOT_IMPLEMENTED, "Not implemented yet")


NEED_INVITE = "You need an invite to join KeyConnect. Ask a group admin for an invite link."
SUSPENDED_TEXT = "Your access is suspended"


def group_required() -> KeyConnectError:
    return KeyConnectError(403, Code.GROUP_REQUIRED, NEED_INVITE)


def suspended() -> KeyConnectError:
    return KeyConnectError(403, Code.SUSPENDED, SUSPENDED_TEXT)


def unauthenticated(message: str = "Please sign in") -> KeyConnectError:
    return KeyConnectError(401, Code.UNAUTHENTICATED, message)


def forbidden(message: str = "You do not have access to this") -> KeyConnectError:
    return KeyConnectError(403, Code.FORBIDDEN, message)


def unavailable(message: str = "Please try again in a moment", retry_after: int = 1) -> KeyConnectError:
    return KeyConnectError(503, Code.UNAVAILABLE, message, {"Retry-After": str(retry_after)})


def rate_limited(retry_after: int) -> KeyConnectError:
    return KeyConnectError(
        429, Code.RATE_LIMITED, "Too many requests, please wait a moment", {"Retry-After": str(retry_after)}
    )


def too_large() -> KeyConnectError:
    return KeyConnectError(413, Code.TOO_LARGE, "This request is too large")


async def handle(request: Request, exc: Exception) -> JSONResponse:
    """The error envelope for a `KeyConnectError` (also rendered by middleware outside the app's handlers)."""
    assert isinstance(exc, KeyConnectError)
    anthropic = "anthropic-version" in request.headers
    return JSONResponse(
        body(exc.code, exc.message, exc.status, anthropic, exc.extra),
        status_code=exc.status,
        headers={ORIGIN_HEADER: "gateway", **exc.headers},
    )


def install(app: FastAPI) -> None:
    app.add_exception_handler(KeyConnectError, handle)


class ErrorDetail(BaseModel):
    type: str
    message: str
    code: int


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


ERROR_RESPONSES: dict[int | str, dict] = {
    "4XX": {"model": ErrorEnvelope, "description": "keyconnect_* refusal"},
    "5XX": {"model": ErrorEnvelope, "description": "keyconnect_* error"},
}
