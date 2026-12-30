"""Anthropic usage headers for the client (gateway-runtime "Anthropic usage headers reach the client").

LiteLLM keeps an upstream's response headers as `llm_provider-<name>` in the answer's `_hidden_params`, so pi never
sees Anthropic's `anthropic-ratelimit-unified-*` (5-hour / weekly window of the account that served). `forward` finds
them for the proxy's `async_post_call_response_headers_hook`, which runs before the first streamed chunk:

- the answer's own hidden params (Chat Completions, Responses, streamed /v1/messages);
- the streamed Responses bridge keeps them on its inner `litellm_custom_stream_wrapper`; the Router wraps that
  stream in `FallbackResponsesStreamWrapper`, whose current source is `_billing_source` (the fallback's after a hop);
- a non-streamed /v1/messages answer is a plain dict without them; LiteLLM's Messages handler writes the raw headers
  to the request's logging object (`model_call_details["response_headers"]`), trusted only when the attempt that
  answered was Anthropic (an earlier failed attempt may have left another account's headers there).

See change: forward-anthropic-ratelimit-headers
"""

from collections.abc import Mapping
from typing import Any

PREFIX = "anthropic-ratelimit-unified-"
PROVIDER = "llm_provider-"


def forward(data: Mapping[str, Any] | None, response: Any) -> dict[str, str]:
    """The `anthropic-ratelimit-unified-*` headers of the upstream answer, unprefixed, values unchanged."""
    source = getattr(response, "_billing_source", None) or response
    for obj in (response, source, getattr(source, "litellm_custom_stream_wrapper", None)):
        got = _unified(_additional_headers(obj))
        if got:
            return got
    lo = (data or {}).get("litellm_logging_obj")
    details = getattr(lo, "model_call_details", None)
    if isinstance(response, dict) and isinstance(details, dict) and details.get("custom_llm_provider") == "anthropic":
        return _unified(details.get("response_headers"))
    return {}


def _additional_headers(obj: Any) -> Any:
    hp = obj.get("_hidden_params") if isinstance(obj, dict) else getattr(obj, "_hidden_params", None)
    return hp.get("additional_headers") if isinstance(hp, dict) else None


def _unified(headers: Any) -> dict[str, str]:
    if not isinstance(headers, Mapping):
        return {}
    out = {}
    for k, v in headers.items():
        name = str(k).lower().removeprefix(PROVIDER)
        if name.startswith(PREFIX):
            out[name] = str(v)
    return out
