"""Provider streams in each upstream dialect, for the fake provider's `sse` replay (shapes as the providers send
them): Anthropic Messages, OpenAI Responses, OpenAI Chat Completions (with DeepSeek/Kimi `reasoning_content`)."""

import json


def claude_answer(blocks: list[dict], stop: str = "tool_use") -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude",
        "content": blocks,
        "stop_reason": stop,
        "usage": {"input_tokens": 5, "output_tokens": 5},
    }


def claude_sse(blocks: list[dict], stop: str = "tool_use") -> list[dict]:
    """An Anthropic Messages stream of `blocks` (thinking, text, tool_use)."""
    start = {**claude_answer([]), "stop_reason": None, "usage": {"input_tokens": 5, "output_tokens": 0}}
    out = [{"event": "message_start", "data": {"type": "message_start", "message": start}}]
    for i, b in enumerate(blocks):
        if b["type"] == "thinking":
            first: dict = {"type": "thinking", "thinking": "", "signature": ""}
            deltas = [
                {"type": "thinking_delta", "thinking": b["thinking"]},
                {"type": "signature_delta", "signature": b["signature"]},
            ]
        elif b["type"] == "tool_use":
            first = {**b, "input": {}}
            deltas = [{"type": "input_json_delta", "partial_json": json.dumps(b["input"])}]
        else:
            first, deltas = {"type": "text", "text": ""}, [{"type": "text_delta", "text": b["text"]}]
        out.append(
            {
                "event": "content_block_start",
                "data": {"type": "content_block_start", "index": i, "content_block": first},
            }
        )
        out += [
            {"event": "content_block_delta", "data": {"type": "content_block_delta", "index": i, "delta": d}}
            for d in deltas
        ]
        out.append({"event": "content_block_stop", "data": {"type": "content_block_stop", "index": i}})
    delta = {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 9}}
    return [
        *out,
        {"event": "message_delta", "data": delta},
        {"event": "message_stop", "data": {"type": "message_stop"}},
    ]


def responses_sse(model: str, items: list[dict]) -> list[dict]:
    """An OpenAI Responses stream whose output is `items` (complete items: added + done per item, then completed)."""
    resp = {"id": "resp_1", "object": "response", "created_at": 1763390000, "model": model, "usage": None}
    events: list[dict] = [{"type": "response.created", "response": {**resp, "status": "in_progress", "output": []}}]
    for i, item in enumerate(items):
        events.append({"type": "response.output_item.added", "output_index": i, "item": item})
        if item["type"] == "function_call":
            events.append(
                {
                    "type": "response.function_call_arguments.done",
                    "output_index": i,
                    "item_id": item["id"],
                    "arguments": item["arguments"],
                }
            )
        events.append({"type": "response.output_item.done", "output_index": i, "item": item})
    usage = {
        "input_tokens": 12,
        "output_tokens": 6,
        "total_tokens": 18,
        "input_tokens_details": {"cached_tokens": 0},
        "output_tokens_details": {"reasoning_tokens": 0},
    }
    done = {**resp, "status": "completed", "output": items, "usage": usage}
    events.append({"type": "response.completed", "response": done})
    return [{"event": e["type"], "data": {**e, "sequence_number": n}} for n, e in enumerate(events)]


def responses_text(text: str) -> dict:
    return {
        "type": "message",
        "id": "msg_2",
        "status": "completed",
        "role": "assistant",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def chat_sse(model: str, *, reasoning: str = "", text: str = "", call: tuple[str, str] | None = None) -> list[dict]:
    """A Chat Completions stream: `reasoning_content` (DeepSeek/Kimi), text, or one tool call `(id, name)`."""
    base = {"id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1763390000, "model": model}
    deltas: list[dict] = [{"role": "assistant", "content": ""}]
    if reasoning:
        deltas.append({"reasoning_content": reasoning})
    if text:
        deltas.append({"content": text})
    if call:
        fn = {"name": call[1], "arguments": "{}"}
        deltas.append({"tool_calls": [{"index": 0, "id": call[0], "type": "function", "function": fn}]})
    chunks = [{**base, "choices": [{"index": 0, "delta": d, "finish_reason": None}]} for d in deltas]
    usage = {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18}
    finish = "tool_calls" if call else "stop"
    chunks.append({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}], "usage": usage})
    return [*({"data": c} for c in chunks), {"data": "[DONE]"}]


def chat_answer(model: str, *, reasoning: str = "", text: str = "", call: tuple[str, str] | None = None) -> dict:
    """The non-streamed Chat Completions answer matching `chat_sse`."""
    msg: dict = {"role": "assistant", "content": text or None}
    if reasoning:
        msg["reasoning_content"] = reasoning
    if call:
        fn = {"name": call[1], "arguments": "{}"}
        msg["tool_calls"] = [{"id": call[0], "type": "function", "function": fn}]
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1763390000,
        "model": model,
        "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if call else "stop"}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18},
    }
