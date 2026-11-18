"""Output guard (spike 2.14): an upstream 200 with no output items is an error, never a success.

Non-streamed: `is_empty(response)` and the success hook raises 502 `keyconnect_empty_output`. Streamed:
`StreamWatch` sees every chunk; at the terminal event with no output so far the iterator hook raises the
same refusal as a `ProxyException`, which LiteLLM serialises in the route's dialect (Responses
`response.failed`, chat error chunk, Messages `error` event).

Unrepresentable items (protocol-conformance "Output items never omitted"): a Chat or Messages client served by a
Responses upstream goes through LiteLLM's Responses -> chat bridge, which turns every item type it has no mapping
for into an empty chunk. `unrepresentable` names such an item in a Responses event or a whole Responses answer;
the deployment-level hooks (they see the upstream Responses objects) note it, the proxy-level hooks refuse with
`unrepresentable_refusal`.

The other way round (a Responses or Chat client served by Anthropic or Gemini), LiteLLM's provider parser drops
every block it has no chat mapping for before any hook sees an answer. `unmapped_upstream` names such a block in
the raw provider data the plugin reads through `log_post_api_call` (docs/architecture.md section 5).
"""

from typing import Any

from keyconnect_plugin import failure
from keyconnect_plugin.events import Dialect

EMPTY_OUTPUT = "keyconnect_empty_output"
EMPTY_MESSAGE = "upstream returned no output items"
UNREPRESENTABLE = "keyconnect_unrepresentable_item"
# item types LiteLLM's Responses -> chat bridge carries (completion_extras/litellm_responses_transformation)
_BRIDGED = frozenset({"message", "function_call", "custom_tool_call", "reasoning"})
_REPRESENTABLE = {
    Dialect.CHAT: _BRIDGED | {"tool_search_call", "tool_search_output"},  # chat provider_specific_fields
    Dialect.MESSAGES: _BRIDGED,
}
_DIALECT_NAME = {
    Dialect.CHAT: "Chat Completions",
    Dialect.MESSAGES: "Anthropic Messages",
    Dialect.RESPONSES: "Responses",
}
# Anthropic content blocks LiteLLM's Anthropic -> chat parser (llms/anthropic/chat) carries on to the chat answer and
# the chat -> Responses bridge (text, reasoning, tool calls, web_search_call, tool_search_output,
# code_interpreter_call, compaction). Any other block (container_upload, mcp_tool_use, web_fetch_tool_result,
# code_execution_tool_result, ...) is dropped by LiteLLM or kept only in hidden fields.
ANTHROPIC_MAPPED = frozenset(
    {
        "text",
        "thinking",
        "redacted_thinking",
        "tool_use",
        "server_tool_use",
        "web_search_tool_result",
        "tool_search_tool_result",
        "bash_code_execution_tool_result",
        "compaction",
    }
)
# Gemini part fields LiteLLM's Gemini parser (llms/vertex_ai/gemini) maps; metadata fields carry no content
GEMINI_MAPPED = frozenset(
    {"text", "thought", "thoughtSignature", "functionCall", "inlineData", "toolCall", "toolResponse"}
)
_GEMINI_METADATA = frozenset({"videoMetadata", "partMetadata", "mediaResolution"})


def _dump(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        return obj
    try:
        return obj.model_dump()
    except Exception:
        return {}


def _message_has_output(item: dict[str, Any]) -> bool:
    if item.get("type") != "message":
        return bool(item)  # function_call, reasoning, ... are output
    return any((p or {}).get("text") or (p or {}).get("refusal") for p in item.get("content") or [])


def is_empty(response: Any) -> bool:
    d = _dump(response)
    if "output" in d:  # Responses
        return not any(_message_has_output(i or {}) for i in d.get("output") or [])
    if "choices" in d:  # Chat Completions
        for ch in d.get("choices") or []:
            msg = ch.get("message") or {}
            if msg.get("content") or msg.get("tool_calls") or msg.get("reasoning_content"):
                return False
        return True
    if d.get("type") == "message":  # Anthropic Messages
        return not d.get("content")
    return False


class StreamWatch:
    """Tracks whether a stream produced output before its terminal event (one per streamed request)."""

    def __init__(self) -> None:
        self.seen_output = False
        self.terminal = False

    def observe(self, chunk: Any) -> bool:
        """Feed one chunk; True when this chunk ends the stream without any output (guard must fire)."""
        raw = chunk.decode(errors="replace") if isinstance(chunk, bytes) else chunk if isinstance(chunk, str) else None
        if raw is not None:  # native /v1/messages: raw SSE text, any chunking
            self.seen_output = self.seen_output or "content_block_start" in raw
            end = "message_stop" in raw
        elif (t := _type(chunk)) is not None:  # Responses typed events
            item = _dump(getattr(chunk, "item", None))
            self.seen_output = (
                self.seen_output
                or t.endswith(".delta")
                or (t == "response.output_item.done" and _message_has_output(item))
            )
            end = t in ("response.completed", "response.incomplete")
        else:  # chat ModelResponseStream
            d = _dump(chunk)
            for ch in d.get("choices") or []:
                delta = ch.get("delta") or {}
                if delta.get("content") or delta.get("tool_calls") or delta.get("reasoning_content"):
                    self.seen_output = True
            end = any(ch.get("finish_reason") for ch in d.get("choices") or [])
        self.terminal = self.terminal or end
        return end and not self.seen_output


def unrepresentable(obj: Any, dialect: Dialect) -> str | None:
    """The type of the first output item in a Responses event or answer that `dialect` has no form for."""
    allowed = _REPRESENTABLE.get(dialect)
    if allowed is None:  # Responses clients get every Responses item as is
        return None
    d = _dump(obj)
    t = _type(obj) or d.get("type")
    if t in ("response.output_item.added", "response.output_item.done"):
        items = [_dump(getattr(obj, "item", None) if not isinstance(obj, dict) else obj.get("item"))]
    elif d.get("object") == "response":
        items = [_dump(i) for i in d.get("output") or []]
    else:
        return None
    for item in items:
        it = item.get("type")
        if it and it not in allowed:
            return str(it)
    return None


def unmapped_upstream(raw: Any) -> str | None:
    """The first Anthropic block type or Gemini part field in raw provider data (one stream event or a whole
    answer) that LiteLLM's translation drops."""
    if not isinstance(raw, dict):
        return None
    if raw.get("type") == "content_block_start":  # Anthropic stream event
        blocks = [raw.get("content_block") or {}]
    elif raw.get("type") == "message":  # Anthropic answer
        blocks = raw.get("content") or []
    else:
        blocks = []
    for b in blocks:
        if isinstance(b, dict) and b.get("type") not in ANTHROPIC_MAPPED:
            return str(b.get("type"))
    for cand in raw.get("candidates") or []:  # Gemini answer or stream event
        for part in ((cand or {}).get("content") or {}).get("parts") or []:
            for field in part if isinstance(part, dict) else ():
                if field not in GEMINI_MAPPED and field not in _GEMINI_METADATA:
                    return str(field)
    return None


def unrepresentable_refusal(item_type: str, dialect: Dialect, from_responses: bool = True) -> Exception:
    """`from_responses`: the item came from a Responses upstream, so the Responses API would carry it."""
    message = (
        f"The provider returned an output item of type '{item_type}' that has no form in the "
        f"{_DIALECT_NAME.get(dialect, str(dialect))} API; the response was stopped instead of omitting it."
    )
    if from_responses and dialect != Dialect.RESPONSES:
        message += " Use the Responses API (openai-responses) for this request."
    return failure.refusal(502, UNREPRESENTABLE, message)


def _type(chunk: Any) -> str | None:
    if isinstance(chunk, dict):
        return None
    t = getattr(chunk, "type", None)
    return None if t is None else str(getattr(t, "value", t))
