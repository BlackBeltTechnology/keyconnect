"""Conversation key (gateway-runtime "Conversation key", spike 2.6).

Order: `previous_response_id` when KeyConnect routed that response (resolved by the caller through
`kc:pinresp:*`), the Responses `prompt_cache_key`, headers `session-id` / `x-client-request-id` (pi),
`x-claude-code-session-id`, `x-session-id`, the Anthropic `metadata.user_id` (opaque), else a hash of the API
key and the first user message. Pins are scoped to the API key (`kc:pin:{key_hash}:{conv_hash}`).
"""

import hashlib
import json
from typing import Any

HEADERS = ("session-id", "x-client-request-id", "x-claude-code-session-id", "x-session-id")


def _h(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:32]


def headers_of(data: dict[str, Any]) -> dict[str, str]:
    psr = data.get("proxy_server_request") or {}
    return {str(k).lower(): str(v) for k, v in (psr.get("headers") or {}).items()}


def first_user_message(data: dict[str, Any]) -> str:
    items = data.get("messages") or data.get("input") or []
    if isinstance(items, str):
        return items
    for it in items if isinstance(items, list) else []:
        if isinstance(it, dict) and it.get("role") == "user":
            return json.dumps(it.get("content"), sort_keys=True, default=str)
    return ""


def conv_hash(data: dict[str, Any], key_hash: str) -> str:
    """Hash of the first explicit conversation key, else of the API key + first user message."""
    if data.get("prompt_cache_key"):
        return _h("pck", str(data["prompt_cache_key"]))
    headers = headers_of(data)
    for name in HEADERS:
        if headers.get(name):
            return _h("hdr", headers[name])
    md = data.get("metadata")
    if isinstance(md, dict) and md.get("user_id"):
        return _h("mdu", str(md["user_id"]))
    return _h("first", key_hash, first_user_message(data))
