"""Claude Code compat for Claude subscription accounts (design D2 amendment; gateway-runtime "Claude Code compat for
Claude subscriptions"). On by default, admin can turn it off (`compat.claudeCode` in the git-managed config file).

Anthropic serves some models on a Claude Pro/Max OAuth token only to Claude Code: without its identity line as the
first system block it answers 429 `rate_limit_error` "Error" with no unified rate-limit headers. For a request on a
Claude subscription deployment (`anthropic` provider, `sk-ant-oat` token) this module
- inserts the identity line as a separate first system block; the client's system prompt follows unchanged
  (Messages `system`, Chat Completions system message; the Responses bridge reaches it as Chat Completions),
- adds `user-agent: claude-cli/<version> (external, cli)`, `x-app: cli` and the `claude-code-20250219` beta,
  merged with the OAuth beta and the client's betas (no duplicates), plus the admin's optional extra headers.
Skipped when the request already comes from Claude Code (client user-agent `claude-cli/*`, or the identity block is
already there) and for Anthropic API-key or Z.ai deployments. The identity block carries no `cache_control`: it is a
constant prefix, so the client's own breakpoints keep caching it, and Anthropic's limit of 4 breakpoints is not
touched. The version is set by hand (no auto-versioning).

Interface: `parse` (config -> `Settings`, raises ValueError), `to_json`, `apply(kwargs, call_type, client_headers,
settings)` -> new kwargs or None (unchanged).
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

IDENTITY = "You are Claude Code, Anthropic's official CLI for Claude."
VERSION = "2.1.327"  # Claude Code release recorded in tests/conformance/fixtures/clients/claude-code.json
BETA = "claude-code-20250219"
OAUTH_BETA = "oauth-2025-04-20"
OAUTH_PREFIX = "sk-ant-oat"
BILLING_PREFIX = "x-anthropic-billing-header:"
CALL_TYPES = frozenset({"acompletion", "completion", "anthropic_messages"})

_FORBIDDEN = frozenset({"authorization", "x-api-key", "proxy-authorization", "cookie", "host"})
_HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+-]*$")
_BETA = re.compile(r"^[a-z0-9][a-z0-9.-]*$")
_KEYS = frozenset({"enabled", "identity", "version", "headers"})


@dataclass(frozen=True)
class Settings:
    enabled: bool = True
    identity: str = IDENTITY
    version: str = VERSION
    headers: tuple[tuple[str, str], ...] = field(default=())  # extra headers, lower-case names

    @property
    def user_agent(self) -> str:
        return f"claude-cli/{self.version} (external, cli)"


def _line(name: str, v: Any) -> str:
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"compat.claudeCode.{name} must be a non-empty string")
    if "\r" in v or "\n" in v or "\x00" in v:
        raise ValueError(f"compat.claudeCode.{name} must not contain CR/LF")
    return v


def parse(raw: Mapping[str, Any] | str | None) -> Settings:
    """`compat.claudeCode` of the config file (or its mirrored JSON). Missing keys take the defaults."""
    if isinstance(raw, str):
        raw = json.loads(raw)
    if raw is None:
        return Settings()
    if not isinstance(raw, Mapping):
        raise ValueError("compat.claudeCode must be a mapping")
    if unknown := sorted(set(raw) - _KEYS):
        raise ValueError(f"compat.claudeCode: unknown key(s) {', '.join(unknown)}")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("compat.claudeCode.enabled must be true or false")
    identity = _line("identity", raw.get("identity", IDENTITY))
    version = _line("version", raw.get("version", VERSION))
    if not _VERSION.match(version):
        raise ValueError("compat.claudeCode.version must look like 2.1.327")
    extra = raw.get("headers") or {}
    if not isinstance(extra, Mapping):
        raise ValueError("compat.claudeCode.headers must be a mapping")
    headers: dict[str, str] = {}
    for name, raw_value in extra.items():
        if not isinstance(name, str) or not _HEADER_NAME.match(name):
            raise ValueError(f"compat.claudeCode.headers: invalid header name {name!r}")
        low = name.lower()
        if low in _FORBIDDEN:
            raise ValueError(f"compat.claudeCode.headers: {low} is not allowed")
        value = _line(f"headers.{name}", raw_value)
        if low == "anthropic-beta" and not all(_BETA.match(b) for b in _betas(value)):
            raise ValueError("compat.claudeCode.headers.anthropic-beta: betas are only additive (plain beta names)")
        headers[low] = value
    return Settings(enabled, identity, version, tuple(sorted(headers.items())))


def to_json(s: Settings) -> str:
    """The form keyconnect-api mirrors into redis-kc (`kc:cfg:compat`); `parse` reads it back."""
    return json.dumps(
        {"enabled": s.enabled, "identity": s.identity, "version": s.version, "headers": dict(s.headers)},
        sort_keys=True,
    )


def is_claude_subscription(kwargs: Mapping[str, Any]) -> bool:
    """Anthropic provider with an OAuth (Claude Pro/Max) token; Anthropic API keys and Z.ai keys are not."""
    key = kwargs.get("api_key")
    if not isinstance(key, str) or not key.startswith(OAUTH_PREFIX):
        return False
    provider = kwargs.get("custom_llm_provider")
    return provider == "anthropic" or (provider is None and str(kwargs.get("model") or "").startswith("anthropic/"))


def _from_claude_code(client_headers: Mapping[str, str] | None) -> bool:
    ua = next((str(v) for k, v in (client_headers or {}).items() if str(k).lower() == "user-agent"), "")
    return ua.lower().startswith("claude-cli/")


def _texts(content: Any) -> list[str]:
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return []


def _has_identity(texts: list[str], identity: str) -> bool:
    rest = [t for t in texts if not t.startswith(BILLING_PREFIX)]
    return bool(rest) and rest[0].strip() == identity.strip()


def _betas(value: Any) -> list[str]:
    return [b.strip() for b in str(value or "").split(",") if b.strip()]


def _headers(kwargs: dict[str, Any], s: Settings) -> None:
    extra = dict(kwargs.get("extra_headers") or {})
    fwd = dict(kwargs.get("headers") or {}) if isinstance(kwargs.get("headers"), dict) else {}
    added = dict(s.headers)
    betas = [BETA, OAUTH_BETA]
    betas += [b for h in (extra, fwd) for k, v in h.items() if str(k).lower() == "anthropic-beta" for b in _betas(v)]
    betas += _betas(added.pop("anthropic-beta", ""))
    ours = {"user-agent": s.user_agent, "x-app": "cli", **added, "anthropic-beta": ",".join(dict.fromkeys(betas))}

    def keep(h: dict[str, Any]) -> dict[str, Any]:  # one copy of each header compat sets, ours
        return {k: v for k, v in h.items() if str(k).lower() not in ours}

    # both places: LiteLLM's Chat Completions path merges betas from `headers` only (its OAuth beta replaces an
    # `extra_headers` one), the Messages path sends `extra_headers`
    kwargs["extra_headers"] = {**keep(extra), **ours}
    kwargs["headers"] = {**keep(fwd), **ours}


def apply(
    kwargs: Mapping[str, Any], call_type: Any, client_headers: Mapping[str, str] | None, s: Settings
) -> dict[str, Any] | None:
    """New deployment kwargs with the identity block and headers, or None when the request is left as it is."""
    ct = str(getattr(call_type, "value", call_type) or "")
    if not s.enabled or ct not in CALL_TYPES or not is_claude_subscription(kwargs):
        return None
    if _from_claude_code(client_headers):
        return None
    block = {"type": "text", "text": s.identity}
    out = dict(kwargs)
    if ct == "anthropic_messages":
        system = kwargs.get("system")
        if _has_identity(_texts(system), s.identity):
            return None
        rest = [{"type": "text", "text": system}] if isinstance(system, str) else list(system or [])
        out["system"] = [block, *rest]
    else:
        msgs = list(kwargs.get("messages") or [])
        lead = []
        for m in msgs:
            if not isinstance(m, dict) or m.get("role") != "system":
                break
            lead += _texts(m.get("content"))
        if _has_identity(lead, s.identity):
            return None
        out["messages"] = [{"role": "system", "content": [block]}, *msgs]
    _headers(out, s)
    return out
