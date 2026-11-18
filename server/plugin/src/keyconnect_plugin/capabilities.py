"""Per-provider capability table (protocol-conformance "Input types validated against a capability table",
"Ignorable Responses-only fields allowlist"; design "No silent drops"; spike 2.7).

The family is the model prefix (`anthropic/...`). Native families get the client's dialect forwarded as is by
LiteLLM (OpenAI Responses/Chat to an `openai/*` or `chatgpt/*` deployment), so nothing can be dropped on the way;
bridged families go through LiteLLM's Responses -> Chat bridge or a Chat transform, which takes only the item and
content types below. An item or content type outside the table is refused with 400 naming it; nothing is sent.
`drift(table, catalog)` keeps the table in line with the catalog's per-model input flags (CI, 4.18).
"""

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from keyconnect_plugin.events import Dialect

log = logging.getLogger("keyconnect")

# Responses input item types OpenAI documents; anything else is unknown everywhere.
RESPONSES_ITEMS = frozenset(
    {
        "message",
        "function_call",
        "function_call_output",
        "reasoning",
        "item_reference",
        "computer_call",
        "computer_call_output",
        "web_search_call",
        "file_search_call",
        "local_shell_call",
        "local_shell_call_output",
        "mcp_call",
        "mcp_list_tools",
        "mcp_approval_request",
        "mcp_approval_response",
        "image_generation_call",
        "code_interpreter_call",
        "custom_tool_call",
        "custom_tool_call_output",
    }
)
BRIDGED_ITEMS = frozenset({"message", "function_call", "function_call_output", "reasoning"})
# Content types (Responses names; Chat parts map onto them through CHAT_PARTS).
ALL_CONTENT = frozenset({"input_text", "output_text", "refusal", "input_image", "input_file", "input_audio"})
TEXT = frozenset({"input_text", "output_text"})
CHAT_PARTS = {"text": "input_text", "image_url": "input_image", "file": "input_file", "input_audio": "input_audio"}

NATIVE = frozenset({"openai", "github-copilot", "moonshotai"})
# Checked-in table: content types each bridged family takes (input_text/output_text always).
CONTENT: dict[str, frozenset[str]] = {
    "anthropic": TEXT | {"input_image", "input_file"},
    "google": TEXT | {"input_image", "input_file", "input_audio"},
    "mistral": TEXT | {"input_image", "input_audio"},
    "zai": TEXT | {"input_image"},
    "deepseek": TEXT | {"input_image"},
    "openrouter": TEXT | {"input_image", "input_file"},
    **{f: ALL_CONTENT for f in NATIVE},
}
# Catalog provider (`litellm_provider`) -> KeyConnect family (model prefix).
CATALOG_FAMILY = {
    "anthropic": "anthropic",
    "openai": "openai",
    "chatgpt": "openai",
    "github_copilot": "github-copilot",
    "github-copilot": "github-copilot",
    "gemini": "google",
    "google": "google",
    "mistral": "mistral",
    "moonshot": "moonshotai",
    "moonshotai": "moonshotai",
    "zai": "zai",
    "deepseek": "deepseek",
    "openrouter": "openrouter",
}
# Deployment `litellm_params.model` provider -> family (model groups without a family prefix).
LITELLM_FAMILY = {
    "anthropic": "anthropic",
    "openai": "openai",
    "chatgpt": "openai",
    "kc_gemini_code_assist": "google",
    "gemini": "google",
    "deepseek": "deepseek",
    "mistral": "mistral",
    "openrouter": "openrouter",
}
CATALOG_FLAGS = {
    "supports_vision": "input_image",
    "supports_pdf_input": "input_file",
    "supports_audio_input": "input_audio",
}

# Ignorable fields (spike 2.7): (dialect, field) -> families that get it passed; every other family has it popped.
EVERY = frozenset({"*"})
IGNORABLE: dict[tuple[Dialect, str], frozenset[str]] = {
    (Dialect.RESPONSES, "store"): EVERY,
    (Dialect.RESPONSES, "include"): EVERY,
    (Dialect.RESPONSES, "prompt_cache_key"): NATIVE,
    (Dialect.RESPONSES, "prompt_cache_retention"): NATIVE,
    (Dialect.CHAT, "store"): NATIVE,
}


class Unsupported(ValueError):
    """An input item or content type the target family does not take (400 naming `type_name`)."""

    def __init__(self, type_name: str, family: str):
        super().__init__(f"Input type {type_name} is not supported by {family} models")
        self.type_name = type_name


def _content_types(content: Any, chat: bool) -> Iterable[str]:
    if not isinstance(content, list):
        return
    for part in content:
        if isinstance(part, dict):
            t = str(part.get("type") or "")
            yield CHAT_PARTS.get(t, t) if chat else t


def check(data: Mapping[str, Any], dialect: Dialect, family: str) -> None:
    """Raise `Unsupported` for the first input item or content type the family's table lacks."""
    if dialect is Dialect.MESSAGES:
        return  # Anthropic-native clients (Claude Code); top-level field guard: see the build log
    native = family in NATIVE
    content_ok = CONTENT.get(family, TEXT)
    if dialect is Dialect.RESPONSES:
        items = data.get("input")
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            t = str(item.get("type") or ("message" if "role" in item else ""))
            if t not in (RESPONSES_ITEMS if native else BRIDGED_ITEMS):
                raise Unsupported(t, family)
            for ct in _content_types(item.get("content"), chat=False):
                if ct not in content_ok:
                    raise Unsupported(ct, family)
    else:
        for msg in data.get("messages") or []:
            if isinstance(msg, dict):
                for ct in _content_types(msg.get("content"), chat=True):
                    if ct not in content_ok:
                        raise Unsupported(ct, family)


def apply_ignorable(data: dict[str, Any], dialect: Dialect, family: str) -> dict[str, str]:
    """Handle the allowlisted fields as the table states (pop or pass), logged at debug level; field -> action."""
    done: dict[str, str] = {}
    for (d, name), passes in IGNORABLE.items():
        if d is dialect and name in data:
            if passes is EVERY or family in passes:
                done[name] = "pass"
            else:
                data.pop(name)
                done[name] = "pop"
    if done:
        log.debug("keyconnect: ignorable fields for %s: %s", family, ", ".join(f"{k}={v}" for k, v in done.items()))
    return done


def drift(content: Mapping[str, frozenset[str]], catalog: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Catalog input flags the checked-in table lacks: sorted `<family> <content type>` lines (empty = no drift)."""
    out = set()
    for row in catalog.values():
        family = CATALOG_FAMILY.get(str(row.get("litellm_provider") or ""))
        if family is None:
            continue
        for flag, ct in CATALOG_FLAGS.items():
            if row.get(flag) and ct not in content.get(family, TEXT):
                out.add(f"{family} {ct}")
    return sorted(out)
