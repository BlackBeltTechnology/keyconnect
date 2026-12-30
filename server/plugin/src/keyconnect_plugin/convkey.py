"""The conversation of a request (gateway-runtime "Conversation key", "LiteLLM gets the conversation id"; change
align-conversation-id): one answer for KeyConnect's pins and for LiteLLM.

Order: `previous_response_id` when KeyConnect routed that response (resolved by the caller through `kc:pinresp:*`), a
top-level `session_id`, `prompt_cache_key`, the session headers clients send, the Anthropic `metadata.user_id` when it
names a session, what LiteLLM found itself, else a hash of the API key and the first user message. LiteLLM's own answer
comes late: it takes a subagent's parent or a trace header for the session. Pins are scoped to the API key
(`kc:pin:{key_hash}:{conv_hash}`); `session_id` is what LiteLLM gets as `litellm_session_id`.
"""

import hashlib
import json
import uuid
from typing import Any

HEADERS = (
    "session-id",  # pi, Codex
    "session_id",
    "x-opencode-session",
    "x-session-affinity",
    "x-claude-code-session-id",
    "x-session-id",
    "x-litellm-session-id",
)
# LiteLLM reads these as a session too, but they name one request or another conversation
NOT_SESSIONS = ("x-litellm-trace-id", "x-parent-session-id")
METADATA = ("metadata", "litellm_metadata")  # LiteLLM's own is the first or the second, by route
GENERATED = "litellm_session_id_generated"
CALLER_SESSION = "litellm_caller_session_id"  # where LiteLLM keeps a session that a trace header displaced


def _h(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:32]


def headers_of(data: dict[str, Any]) -> dict[str, str]:
    psr = data.get("proxy_server_request") or {}
    return {str(k).lower(): str(v) for k, v in (psr.get("headers") or {}).items()}


def first_user_message(data: dict[str, Any]) -> str:
    items = data.get("messages") or data.get("input") or data.get("prompt") or []
    if isinstance(items, str):
        return items
    for it in items if isinstance(items, list) else []:
        if isinstance(it, str):
            return it
        if isinstance(it, dict) and it.get("role") == "user":
            return json.dumps(it.get("content"), sort_keys=True, default=str)
    return ""


def _found_by_litellm(data: dict[str, Any], headers: dict[str, str]) -> str | None:
    metas = [m for m in (data.get(k) for k in METADATA) if isinstance(m, dict)]
    found = [m.get(CALLER_SESSION) for m in metas]
    if not any(m.get(GENERATED) for m in metas):
        found += [data.get("litellm_session_id"), *(m.get("session_id") for m in metas)]
    wrong = {headers.get(h) for h in NOT_SESSIONS}
    return next((str(v) for v in found if v and str(v) not in wrong), None)


def conv_hash(data: dict[str, Any], key_hash: str) -> str:
    """Hash of the first explicit conversation key, else of the API key + first user message."""
    if data.get("session_id"):
        return _h("sid", str(data["session_id"]))
    if data.get("prompt_cache_key"):
        return _h("pck", str(data["prompt_cache_key"]))
    headers = headers_of(data)
    for name in HEADERS:
        if headers.get(name):
            return _h("hdr", headers[name])
    md = data.get("metadata")
    if isinstance(md, dict) and "session" in str(md.get("user_id") or ""):
        return _h("mdu", str(md["user_id"]))
    found = _found_by_litellm(data, headers)
    if found:
        return _h("llm", found)
    first = first_user_message(data)
    if not first:  # nothing to go by: its own conversation
        return _h("call", str(data.get("litellm_call_id") or uuid.uuid4()))
    return _h("first", key_hash, first)


def session_id(conv: str, key_hash: str) -> str:
    """`litellm_session_id` of a conversation: a UUID, so it fits every provider and holds no client text; other
    people's requests on the same account get another one."""
    return str(uuid.UUID(_h("session", key_hash, conv)))
