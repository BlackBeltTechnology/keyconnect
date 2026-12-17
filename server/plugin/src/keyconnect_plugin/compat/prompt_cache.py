"""Prompt caching on Anthropic requests (gateway-runtime "Prompt caching on Anthropic requests", change
fix-claude-prompt-caching).

pi sends Claude through KeyConnect over the Responses API with an OpenAI `prompt_cache_key`, which Anthropic ignores,
and LiteLLM's Anthropic transform adds no `cache_control`: Anthropic cached nothing and every turn paid the whole
context (0.4.0 drained Claude 5-hour windows in minutes). For a request routed to Anthropic itself that carries no
breakpoint of its own, this sets Anthropic's top-level automatic breakpoint, which caches the prefix up to the last
cacheable block and moves with the conversation. A request with its own breakpoints is left as it is, so the
4-breakpoint limit is never exceeded.

Only Anthropic's own API: no `api_base`, or one on `api.anthropic.com`. Anthropic-compatible hosts (Z.ai, a user's
gateway), Bedrock and Vertex are left alone: whether they accept the field is not known. Off switch for operators:
`KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off` in the LiteLLM environment.

Interface: `apply(kwargs, call_type)` -> new kwargs or None (unchanged). Pure apart from reading the switch.
"""

import os
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

BREAKPOINT = {"type": "ephemeral"}
CALL_TYPES = frozenset({"acompletion", "completion", "aresponses", "responses", "anthropic_messages"})
ANTHROPIC_HOSTS = frozenset({"api.anthropic.com"})  # tests add their fake provider's host
SWITCH = "KEYCONNECT_ANTHROPIC_PROMPT_CACHE"


def is_anthropic_api(kwargs: Mapping[str, Any]) -> bool:
    provider = kwargs.get("custom_llm_provider")
    if not (provider == "anthropic" or (provider is None and str(kwargs.get("model") or "").startswith("anthropic/"))):
        return False
    base = kwargs.get("api_base")
    if not base:
        return True
    base = str(base)
    return urlsplit(base if "//" in base else f"https://{base}").hostname in ANTHROPIC_HOSTS


def _has_breakpoint(o: Any) -> bool:
    """A `cache_control` with a value on a content block, message, system block or tool. Tool `input_schema` is a
    JSON schema (a property may be named `cache_control`), so it is not searched."""
    if isinstance(o, dict):
        if o.get("cache_control") is not None:
            return True
        return any(_has_breakpoint(v) for k, v in o.items() if k not in ("input_schema", "parameters"))
    if isinstance(o, list):
        return any(_has_breakpoint(v) for v in o)
    return False


def apply(kwargs: Mapping[str, Any], call_type: Any) -> dict[str, Any] | None:
    if os.environ.get(SWITCH, "").strip().lower() in ("off", "0", "false"):
        return None
    ct = str(getattr(call_type, "value", call_type) or "")
    if ct not in CALL_TYPES or not is_anthropic_api(kwargs):
        return None
    if kwargs.get("cache_control") is not None or any(
        _has_breakpoint(kwargs.get(k)) for k in ("system", "messages", "input", "tools")
    ):
        return None
    return {**kwargs, "cache_control": dict(BREAKPOINT)}
