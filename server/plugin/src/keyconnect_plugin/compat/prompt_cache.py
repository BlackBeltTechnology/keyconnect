"""Prompt caching (gateway-runtime "Prompt caching on every provider"; changes fix-claude-prompt-caching,
prompt-caching-all-providers).

pi sends Claude through KeyConnect over the Responses API with an OpenAI `prompt_cache_key`, which Anthropic ignores,
and LiteLLM's Anthropic transform adds no `cache_control`: Anthropic cached nothing and every turn paid the whole
context (0.4.0 drained Claude 5-hour windows in minutes). Automatic caches (OpenAI, ChatGPT, Kimi, DeepSeek, Gemini)
need nothing here; an Anthropic model needs a breakpoint wherever its upstream wants one (D2, by upstream, not by
model prefix):

- Anthropic's own API (`anthropic` provider, no `api_base` or one on `ANTHROPIC_HOSTS`): top-level automatic
  breakpoint `cache_control`, which caches the prefix up to the last cacheable block and moves with the conversation.
- OpenRouter with an `anthropic/` model: the same top-level `cache_control` (OpenRouter's automatic caching), sent
  through `extra_body` (LiteLLM's OpenAI-compatible path forwards it into the body).
- GitHub Copilot (`openai` provider on `COPILOT_DOMAINS`) with a `claude-` model over chat completions:
  `copilot_cache_control` on the first system message and on the last message (what VS Code sends; 2 of Anthropic's
  4 breakpoints).

A request with its own breakpoints is left as it is, so the 4-breakpoint limit is never exceeded. Anthropic-compatible
hosts (Z.ai, a user's gateway), Bedrock and Vertex are left alone: whether they need the field is measured first
(design D1). Off switch for operators: `KEYCONNECT_PROMPT_CACHE=off` (old name `KEYCONNECT_ANTHROPIC_PROMPT_CACHE`
still read) in the LiteLLM environment.

Interface: `apply(kwargs, call_type)` -> new kwargs or None (unchanged). Pure apart from reading the switch.
"""

import hashlib
import os
import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

BREAKPOINT = {"type": "ephemeral"}
CALL_TYPES = frozenset({"acompletion", "completion", "aresponses", "responses", "anthropic_messages"})
ANTHROPIC_HOSTS = frozenset({"api.anthropic.com"})  # tests add their fake provider's host
COPILOT_DOMAINS = frozenset({"githubcopilot.com"})  # host or a subdomain (api.individual.githubcopilot.com)
SWITCHES = ("KEYCONNECT_PROMPT_CACHE", "KEYCONNECT_ANTHROPIC_PROMPT_CACHE")
COPILOT_MARK = "copilot_cache_control"
GEMINI_CODE_ASSIST = "kc_gemini_code_assist"  # gemini_code_assist.PROVIDER (not imported: that pulls LiteLLM)


def _host(kwargs: Mapping[str, Any]) -> str | None:
    base = kwargs.get("api_base")
    if not base:
        return None
    base = str(base)
    return urlsplit(base if "//" in base else f"https://{base}").hostname


def _provider_and_model(kwargs: Mapping[str, Any]) -> tuple[str | None, str]:
    """(LiteLLM provider, model id without it): from `custom_llm_provider`, else the model prefix."""
    model = str(kwargs.get("model") or "")
    provider = kwargs.get("custom_llm_provider")
    if provider is None and "/" in model:
        provider, model = model.split("/", 1)
    elif provider is not None and model.startswith(f"{provider}/"):
        model = model.split("/", 1)[1]
    return provider, model


def _test_hosts() -> frozenset[str]:
    """`KEYCONNECT_TEST_PROMPT_CACHE_HOSTS` (comma-separated): the test stack's fake provider counts as Anthropic's
    and Copilot's host. Honoured only with `KEYCONNECT_TEST_CLOCK=1` (test stacks only)."""
    if os.environ.get("KEYCONNECT_TEST_CLOCK") != "1":
        return frozenset()
    return frozenset(
        h.strip() for h in os.environ.get("KEYCONNECT_TEST_PROMPT_CACHE_HOSTS", "").split(",") if h.strip()
    )


def is_anthropic_api(kwargs: Mapping[str, Any]) -> bool:
    provider, _ = _provider_and_model(kwargs)
    if provider != "anthropic":
        return False
    host = _host(kwargs)
    return host is None or host in ANTHROPIC_HOSTS | _test_hosts()


def target(kwargs: Mapping[str, Any]) -> str | None:
    """Which breakpoint the upstream needs: "anthropic", "openrouter", "copilot", or None (automatic or no cache)."""
    if is_anthropic_api(kwargs):
        return "anthropic"
    provider, model = _provider_and_model(kwargs)
    if provider == "openrouter" and model.startswith("anthropic/"):
        return "openrouter"
    host = _host(kwargs) or ""
    if (
        provider == "openai"
        and model.startswith("claude-")
        and any(host == d or host.endswith(f".{d}") for d in COPILOT_DOMAINS | _test_hosts())
    ):
        return "copilot"
    return None


def _has_breakpoint(o: Any) -> bool:
    """A `cache_control` (or Copilot's `copilot_cache_control`) with a value on a content block, message, system
    block or tool. Tool `input_schema` is a JSON schema (a property may be named `cache_control`), so it is not
    searched."""
    if isinstance(o, dict):
        if o.get("cache_control") is not None or o.get(COPILOT_MARK) is not None:
            return True
        return any(_has_breakpoint(v) for k, v in o.items() if k not in ("input_schema", "parameters"))
    if isinstance(o, list):
        return any(_has_breakpoint(v) for v in o)
    return False


def _copilot(kwargs: Mapping[str, Any]) -> dict[str, Any] | None:
    messages = kwargs.get("messages")
    if not isinstance(messages, list) or not messages:
        return None  # Copilot's breakpoint lives on chat messages; other shapes are sent as they are
    out = list(messages)
    first_system = next(
        (n for n, m in enumerate(out) if isinstance(m, dict) and m.get("role") in ("system", "developer")), None
    )
    marks = {len(out) - 1} if first_system is None else {first_system, len(out) - 1}
    for n in marks:
        if isinstance(out[n], dict):
            out[n] = {**out[n], COPILOT_MARK: dict(BREAKPOINT)}
    return {**kwargs, "messages": out}


def _extra(kwargs: Mapping[str, Any], **fields: Any) -> dict[str, Any] | None:
    """`fields` merged into `extra_body` (LiteLLM merges it into the upstream body after its transform); None when
    every field is already there."""
    extra = kwargs.get("extra_body")
    extra = dict(extra) if isinstance(extra, Mapping) else {}
    if all(extra.get(k) is not None for k in fields):
        return None
    return {**kwargs, "extra_body": {**extra, **{k: v for k, v in fields.items() if extra.get(k) is None}}}


def _session(kwargs: Mapping[str, Any], conv: str | None) -> dict[str, Any] | None:
    """Cache routing fields for automatic caches (D3): ChatGPT gets the client's `prompt_cache_key` back in the
    body (LiteLLM's ChatGPT transform keeps only an allowlist and sends the key just as the `session_id` header; pi
    and the Codex CLI send both); Code Assist gets `session_id` = the conversation key as a GUID (the Gemini CLI
    sends one per session; Code Assist's implicit cache is per session)."""
    provider, _ = _provider_and_model(kwargs)
    if provider == "chatgpt" and isinstance(kwargs.get("prompt_cache_key"), str) and kwargs["prompt_cache_key"]:
        return _extra(kwargs, prompt_cache_key=kwargs["prompt_cache_key"])
    if provider == GEMINI_CODE_ASSIST and conv:
        return _extra(kwargs, session_id=str(uuid.UUID(hashlib.sha256(conv.encode()).hexdigest()[:32])))
    return None


def apply(kwargs: Mapping[str, Any], call_type: Any, conv: str | None = None) -> dict[str, Any] | None:
    """`conv`: the request's conversation key hash (gateway-runtime "Conversation key"), when known."""
    if any(os.environ.get(s, "").strip().lower() in ("off", "0", "false") for s in SWITCHES):
        return None
    ct = str(getattr(call_type, "value", call_type) or "")
    if ct not in CALL_TYPES:
        return None
    kind = target(kwargs)
    if kind is None:
        return _session(kwargs, conv)
    if kind is None:
        return None
    if kwargs.get("cache_control") is not None or any(
        _has_breakpoint(kwargs.get(k)) for k in ("system", "messages", "input", "tools")
    ):
        return None
    if kind == "anthropic":
        return {**kwargs, "cache_control": dict(BREAKPOINT)}
    if kind == "openrouter":
        return _extra(kwargs, cache_control=dict(BREAKPOINT))
    return _copilot(kwargs)
