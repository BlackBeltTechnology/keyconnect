"""Failure origin and class (spike 2.9), KeyConnect refusals, and the cooldown a failure sets.

origin = provider  <=> the exception has `failed_deployment_id` and `litellm_response_headers` (LiteLLM's
mapping of an upstream answer), or the connection was refused or lost (no response, so no headers); `gateway` for
KeyConnect refusals (`keyconnect_*`); else `litellm` (its own key limits). Only provider failures cool an account down.

A Claude subscription 429 (account quota header kind `anthropic_unified`) is a real window exhaustion only when the
unified headers say so (status `rejected`, or a window's utilization >= 1); without unified headers, or with the
status still allowed, Anthropic refused that one model (it serves some models on a subscription only to Claude
Code): cooldown `model`, for that (account, model) only, and the provider's type and secret-scrubbed message are
kept so the client gets them when no other account serves the model.
"""

import contextlib
import json
import logging
import re
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from keyconnect_plugin.events import Origin, StatusClass
from keyconnect_plugin.logscrub import for_client, hide, secrets

log = logging.getLogger("keyconnect.failure")
MAX_COOLDOWN_MS = 31 * 86400 * 1000
ORIGIN_HEADER = "x-keyconnect-origin"


def stream_timeout(total_s: int) -> Exception:
    """The provider stream ran past the total limit (600 s): a timeout; the client gets a stream error."""
    from litellm import Timeout

    return Timeout(message=f"provider stream exceeded {total_s} s", model="", llm_provider="")


def refusal(status: int, code: str, message: str, retry_after_s: int | None = None) -> Exception:
    """A KeyConnect refusal that keeps its headers on every route, incl. /v1/messages (spike 2.9)."""
    from litellm.proxy._types import ProxyException

    headers = {ORIGIN_HEADER: "gateway"}
    if retry_after_s is not None:
        headers["retry-after"] = str(retry_after_s)
    return ProxyException(
        message=message,
        type=code,
        param=None,
        code=status,
        headers=headers,
        provider_specific_fields={"error": {"type": code, "message": message}},
    )


def answer(e: BaseException, f: "Failure", openai: bool) -> Exception:
    """A (cleaned) provider error as the final answer. As LiteLLM's own type: the only one whose headers reach a
    Messages client. An overload is 503 in the OpenAI formats, as LiteLLM answers it there."""
    from litellm.proxy._types import ProxyException

    etype, message = provider_error(e, f.error_type or "api_error")
    message = for_client(message)
    hide(message)  # may quote the prompt: for the client, never for a log
    status = (503 if openai else 529) if f.status_class is StatusClass.OVERLOADED else f.http_status
    out = ProxyException(message=message, type=etype, param=None, code=status, headers={ORIGIN_HEADER: "provider"})
    # `classify` takes it for the provider's
    out.failed_deployment_id = getattr(e, "failed_deployment_id", None) or "?"  # type: ignore[attr-defined]
    out.litellm_response_headers = {}  # type: ignore[attr-defined]
    return out


@dataclass(frozen=True)
class Failure:
    origin: Origin
    status_class: StatusClass
    http_status: int
    error_type: str | None
    cooldown: str | None = None  # 429 | 5xx | timeout | model (per-(account, model) refusal)
    reset_ms: int = 0
    refresh: bool = False  # provider 401: ask keyconnect-api for one refresh
    provider_type: str = ""  # the provider's own error type and message (secrets scrubbed), on a model refusal
    provider_message: str = ""


UNIFIED = "anthropic-ratelimit-unified-"


def window_exhausted(h: dict[str, str]) -> bool:
    """Unified rate-limit headers of a Claude subscription 429 say a window is used up."""
    for name, v in h.items():
        if not name.startswith(UNIFIED):
            continue
        if name.endswith("status") and v.strip().lower() == "rejected":
            return True
        if name.endswith("-utilization"):
            try:
                if float(v) >= 1:
                    return True
            except ValueError:
                continue
    return False


def provider_error(e: BaseException, fallback_type: str) -> tuple[str, str]:
    """(type, message) of the provider's error body inside LiteLLM's exception text; secrets scrubbed only."""
    text = str(getattr(e, "message", None) or e)
    text = text.split("Exception - ", 1)[1] if "Exception - " in text else text.split(": ", 1)[-1]
    etype, message = fallback_type, text.strip()
    if "{" in text:
        try:
            body = json.JSONDecoder().raw_decode(text[text.index("{") :])[0]  # a stream's error ends in `'`
            err = body.get("error") if isinstance(body.get("error"), dict) else body
            etype = str(err.get("type") or etype)
            message = str(err.get("message") if err.get("message") is not None else message)
        except (ValueError, AttributeError):
            pass
    return etype, secrets(message)[:2000]


_OWNER_HEADER = re.compile(r"organization|project", re.I)


def _relayed(e: BaseException) -> dict[str, Any]:
    """The provider headers LiteLLM relays with this error: of the error, its response, or its own copy."""
    for h in (getattr(e, "headers", None), getattr(getattr(e, "response", None), "headers", None)):
        if h:
            return dict(h)
    return dict(getattr(e, "litellm_response_headers", None) or {})


def set_headers(e: BaseException, headers: dict[str, Any]) -> None:
    """Replaces them in every place LiteLLM looks at; `classify` reads the last one."""
    if getattr(e, "headers", None):
        e.headers = {k: str(v) for k, v in headers.items()}  # type: ignore[attr-defined]
    response: Any = getattr(e, "response", None)
    if getattr(response, "headers", None):
        response.headers = httpx.Headers({k: str(v) for k, v in headers.items()})
    if getattr(e, "litellm_response_headers", None) is not None or headers:
        e.litellm_response_headers = headers  # type: ignore[attr-defined]


def take_retry_after(e: BaseException, shared: Any) -> None:
    """LiteLLM's retry loop sleeps out a provider's Retry-After below a minute before it asks for another account; the
    client waits with it. `e` is the hook's copy of the error: its response and `shared` (its first headers) are the
    original's too. The copy keeps the value for the cooldown."""
    response: Any = getattr(e, "response", None)
    held: list[Any] = [shared, getattr(response, "headers", None)]
    for h in held:
        for name in [k for k in (h or {}) if str(k).lower() == "retry-after"]:
            with contextlib.suppress(TypeError, KeyError):
                del h[name]


def scrub(e: BaseException, key: str = "") -> None:
    """Cleans a provider's error in place, before LiteLLM retries, logs or answers with it (web-security)."""

    def clean(v: Any) -> Any:
        if isinstance(v, str):
            return for_client(v, key)
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        return type(v)(clean(x) for x in v) if isinstance(v, list | tuple) else v

    for name in ("message", "body", "provider_specific_fields", "litellm_debug_info"):
        if (v := getattr(e, name, None)) is not None and (cleaned := clean(v)) != v:
            with contextlib.suppress(AttributeError):
                setattr(e, name, cleaned)
    e.args = clean(e.args)
    set_headers(e, {k: v for k, v in _relayed(e).items() if not _OWNER_HEADER.search(str(k))})


def _headers(e: BaseException) -> dict[str, str]:
    h = getattr(e, "litellm_response_headers", None) or {}
    try:
        return {str(k).lower(): str(v) for k, v in dict(h).items()}
    except (TypeError, ValueError):
        return {}


def reset_from_headers(h: dict[str, str], now_ms: int) -> int:
    """Provider reset time (epoch ms) from rate-limit headers, 0 when none."""
    ra = h.get("retry-after")
    if ra:
        try:
            return now_ms + int(float(ra) * 1000)
        except ValueError:
            try:
                return int(parsedate_to_datetime(ra).timestamp() * 1000)
            except (TypeError, ValueError):
                pass
    for name in ("anthropic-ratelimit-unified-reset", "x-ratelimit-reset"):
        v = h.get(name)
        if v:
            try:
                return int(float(v) * 1000)
            except ValueError:
                continue
    return 0


_UNREACHABLE = re.compile(  # with a space: every `APIConnectionError`, also LiteLLM's own, has the name in its text
    r"Cannot connect to |Connection error|Server disconnected|All connection attempts failed"
    r"|Connection (?:reset|aborted|closed|refused|lost)|RemoteProtocolError",
    re.I,
)


# a pooled connection the provider closed while the request went out (aiohttp, httpx; the
# OpenAI client says "Connection error" to all of them): it saw no request
_DROPPED = re.compile(r"Server disconnected|Connection (?:reset|error)|RemoteProtocolError", re.I)


def dropped(e: BaseException) -> bool:
    """The connection ended without a byte of an answer: worth one more try on the same account."""
    text = str(getattr(e, "message", None) or e)
    return getattr(e, "litellm_response_headers", None) is None and _DROPPED.search(text) is not None


def _status(e: BaseException) -> int:
    for attr in ("status_code", "code"):
        try:
            return int(getattr(e, attr, None))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
    return 500


def classify(
    e: BaseException, now_ms: int | None = None, deployment_id: str | None = None, quota_kind: str | None = None
) -> Failure:
    """`deployment_id`: the deployment a deployment-scope hook ran for (`failed_deployment_id` is stamped later);
    `quota_kind`: the account's quota header kind (`anthropic_unified` = Claude subscription)."""
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    status = _status(e)
    etype = getattr(e, "type", None)
    etype = etype if isinstance(etype, str) else None
    if (etype or "").startswith("keyconnect_") or (getattr(e, "headers", None) or {}).get(ORIGIN_HEADER) == "gateway":
        cls = StatusClass.KEYCONNECT_NO_ROOM if etype == "keyconnect_no_room" else StatusClass.GATEWAY_REFUSAL
        return Failure(Origin.GATEWAY, cls, status, etype)
    called = getattr(e, "failed_deployment_id", None) or deployment_id
    # a provider timeout has no response (no headers) but is still the provider's (cooldown rules)
    timed_out = "Timeout" in type(e).__name__
    # nor has a refused or lost connection; any other error without a response is LiteLLM's own (a request it can't map)
    lost = status >= 500 and _UNREACHABLE.search(str(getattr(e, "message", None) or e)) is not None
    provider = called and (getattr(e, "litellm_response_headers", None) is not None or timed_out or lost)
    if not provider:
        cls = StatusClass.KEY_LIMIT if status == 429 else StatusClass.REQUEST_ERROR
        return Failure(Origin.LITELLM, cls, status, etype or type(e).__name__)
    name = type(e).__name__
    if status == 429:
        h = _headers(e)
        if quota_kind == "anthropic_unified" and not window_exhausted(h):
            ra = reset_from_headers({"retry-after": h["retry-after"]}, now_ms) if h.get("retry-after") else 0
            ptype, msg = provider_error(e, "rate_limit_error")
            return Failure(Origin.PROVIDER, StatusClass.PROVIDER_QUOTA, 429, ptype, "model", ra, False, ptype, msg)
        reset = reset_from_headers(h, now_ms)
        return Failure(Origin.PROVIDER, StatusClass.PROVIDER_QUOTA, 429, "rate_limit_error", "429", reset)
    if "Timeout" in name or status == 408:
        return Failure(Origin.PROVIDER, StatusClass.PROVIDER_ERROR, status, "timeout", "timeout")
    if status >= 500:
        if status == 529 or "overloaded" in str(getattr(e, "message", e)).lower():
            return Failure(Origin.PROVIDER, StatusClass.OVERLOADED, status, "overloaded_error")
        return Failure(Origin.PROVIDER, StatusClass.PROVIDER_ERROR, status, "api_error", "5xx")
    if status == 401:
        return Failure(Origin.PROVIDER, StatusClass.REQUEST_ERROR, 401, "authentication_error", refresh=True)
    return Failure(Origin.PROVIDER, StatusClass.REQUEST_ERROR, status, etype or name)


def retryable(f: Failure) -> bool:
    """Gateway retry only for a provider 401 (refresh asked), 429, 5xx or timeout (gateway-runtime retry rule)."""
    status = f.http_status
    return f.origin is Origin.PROVIDER and (status in (401, 408, 429) or status >= 500 or bool(f.cooldown))


def check_reset(account_id: str, reset_ms: int, now_ms: int) -> None:
    """Log resets beyond the 31-day clamp as anomalies (the Lua op clamps)."""
    if reset_ms - now_ms > MAX_COOLDOWN_MS:
        log.warning(
            "keyconnect: cooldown anomaly account=%s reset_in_s=%d clamped to 31 d",
            account_id,
            (reset_ms - now_ms) // 1000,
        )
