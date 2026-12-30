"""Three guards so that no thinking block is ever taken out of a conversation (docs/architecture.md section 5).

1. D2: LiteLLM's /v1/messages handler retries a 400 about a thinking block by stripping every thinking block and the
   `thinking` param and re-sending (`BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error`). No
   setting turns that off, so the plugin answers False for those errors: the client gets the provider's original 400
   (origin provider). Other retry reasons keep LiteLLM's behaviour. Conformance 4.10 fails when it stops working.
2. Adjacent blocks of a text answer: over Responses LiteLLM replays no thinking at all when a plain text answer has
   several blocks without a position mark (`_kept_on_text_answer`), although Claude writes such pairs (thinking, then
   narration). Its replay asks `text_split_at_thinking_blocks` whether their place is known; the guard says yes. Not
   when the request has a server-side tool: a hidden step may lie between the blocks, and Claude refuses them side by
   side then. The same holds for a text before a client tool call, where LiteLLM keeps only the newest
   (`_are_side_by_side_thinking_blocks_of_unknown_place`). LiteLLM also calls the first function to build answers, with
   a list instead of a tuple: unchanged.
3. Native /v1/messages runs in Python: LiteLLM's Rust path strips thinking and re-sends on its own, past guard 1, and
   `LITELLM_RUST` does not turn it off for Claude (`rust_bridge.catalog.RULES`: RUST_REQUIRED). The guard sets that one
   rule to PYTHON_ONLY; LiteLLM keeps the Python handler.
"""

import dataclasses
import importlib
from contextvars import ContextVar
from types import ModuleType
from typing import Any

from litellm.llms.anthropic.common_utils import (
    is_anthropic_missing_leading_thinking_error,
    is_anthropic_thinking_strip_error,
    is_narration_block,
)
from litellm.llms.base_llm.anthropic_messages.transformation import BaseAnthropicMessagesConfig
from litellm.rust_bridge import catalog

ORIGINAL = BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error
SPLIT = "text_split_at_thinking_blocks"
UNKNOWN = "_are_side_by_side_thinking_blocks_of_unknown_place"  # before a text and a tool call: only the newest stays
CLIENT_TOOLS = frozenset({"function", "custom"})  # run by the client: LiteLLM keeps every block around their calls
_server_tools: ContextVar[bool] = ContextVar("kc_server_tools", default=False)


def bridge() -> ModuleType:
    """LiteLLM's Responses -> Chat bridge (`litellm.responses` is a function, so no plain import)."""
    return importlib.import_module("litellm.responses.litellm_completion_transformation.transformation")


ORIGINAL_SPLIT = getattr(bridge(), SPLIT)
ORIGINAL_UNKNOWN = getattr(bridge(), UNKNOWN)


def _keep_thinking(self: Any, e: Any, *args: Any, **kwargs: Any) -> bool:
    text = e.response.text
    if e.response.status_code == 400 and (
        is_anthropic_thinking_strip_error(text) or is_anthropic_missing_leading_thinking_error(text)
    ):
        return False
    return ORIGINAL(self, e, *args, **kwargs)


def _placed(content: Any, blocks: Any) -> Any:
    split = ORIGINAL_SPLIT(content, blocks)
    if split is not None or not isinstance(blocks, tuple) or len(blocks) < 2:
        return split
    if any(b.get("text_offset") is not None for b in blocks):
        return None
    return () if not _server_tools.get() or all(map(is_narration_block, blocks[1:])) else None


def _unknown_place(reasoning_messages: Any) -> bool:
    return _server_tools.get() and ORIGINAL_UNKNOWN(reasoning_messages)


def _in_python(rule: catalog.RouteRule) -> catalog.RouteRule:
    if rule.route is not catalog.Route.MESSAGES or rule.rollout is catalog.Rollout.PYTHON_ONLY:
        return rule
    return dataclasses.replace(rule, rollout=catalog.Rollout.PYTHON_ONLY)


def note_request(data: dict[str, Any]) -> None:
    """Pre-call: does the request offer a tool the provider runs itself?"""
    items = data["input"] if isinstance(data.get("input"), list) else []
    lists = [data.get("tools"), *(i.get("tools") for i in items if isinstance(i, dict) and "tools" in i)]
    kinds = [t.get("type", "function") for ts in lists if isinstance(ts, list) for t in ts if isinstance(t, dict)]
    _server_tools.set(any(k not in CLIENT_TOOLS for k in kinds))


def install() -> None:
    BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error = _keep_thinking  # type: ignore[method-assign]
    setattr(bridge(), SPLIT, _placed)
    setattr(bridge(), UNKNOWN, _unknown_place)
    catalog.RULES = tuple(_in_python(r) for r in catalog.RULES)  # type: ignore[misc]


def installed() -> bool:
    kept = BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error is _keep_thinking
    placed = getattr(bridge(), SPLIT) is _placed and getattr(bridge(), UNKNOWN) is _unknown_place
    return kept and placed and all(_in_python(r) is r for r in catalog.RULES)
