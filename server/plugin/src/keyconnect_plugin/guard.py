"""Output guard (spike 2.14): an upstream 200 with no output items is an error, never a success.

Non-streamed: `is_empty(response)` and the success hook raises 502 `keyconnect_empty_output`. Streamed:
`StreamWatch` sees every chunk; at the terminal event with no output so far the iterator hook raises the
same refusal as a `ProxyException`, which LiteLLM serialises in the route's dialect (Responses
`response.failed`, chat error chunk, Messages `error` event).
"""

from typing import Any

EMPTY_OUTPUT = "keyconnect_empty_output"
EMPTY_MESSAGE = "upstream returned no output items"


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


def _type(chunk: Any) -> str | None:
    if isinstance(chunk, dict):
        return None
    t = getattr(chunk, "type", None)
    return None if t is None else str(getattr(t, "value", t))
