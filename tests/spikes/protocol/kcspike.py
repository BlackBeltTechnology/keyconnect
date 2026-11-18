"""Shared helpers for protocol spikes 2.8, 2.9, 2.14: call each client route through Caddy and summarise the answer."""

import json

import httpx
from kcstack import PROXY

ROUTES = {"chat": "/v1/chat/completions", "responses": "/v1/responses", "messages": "/v1/messages"}
TARGETS = {"openai": ("openai/gpt-5.1", "gpt-5.1"), "anthropic": ("anthropic/claude-sonnet-4-5", "claude-sonnet-4-5")}


def body_for(route: str, model: str, stream: bool) -> dict:
    if route == "chat":
        return {"model": model, "messages": [{"role": "user", "content": "hi"}], "stream": stream, "max_tokens": 64}
    if route == "responses":
        return {"model": model, "input": "hi", "stream": stream, "max_output_tokens": 64}
    return {"model": model, "max_tokens": 64, "messages": [{"role": "user", "content": "hi"}], "stream": stream}


def _events(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if raw == "[DONE]":
            out.append("[DONE]")
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            out.append("raw:" + raw[:40])
            continue
        if "error" in d and d.get("type") in (None, "error"):
            out.append("error:" + str((d.get("error") or {}).get("type") or (d.get("error") or {}).get("code")))
        elif d.get("type"):
            out.append(d["type"])
        elif d.get("object") == "chat.completion.chunk":
            ch = (d.get("choices") or [{}])[0] if d.get("choices") else {}
            delta = ch.get("delta") or {}
            out.append(
                "chunk"
                + (":content" if delta.get("content") else "")
                + (f":{ch.get('finish_reason')}" if ch.get("finish_reason") else "")
            )
        else:
            out.append("?" + ",".join(sorted(d))[:40])
    return out


def call(
    master_key: str, route: str, model: str, stream: bool, extra: dict | None = None, key: str | None = None
) -> dict:
    """POST one request; returns {status, headers (kc-relevant), json|events, text}."""
    body = {**body_for(route, model, stream), **(extra or {})}
    hdrs = {"Authorization": f"Bearer {key or master_key}"}
    if route == "messages":
        hdrs["anthropic-version"] = "2023-06-01"
    transport_error = None
    with httpx.Client(timeout=60) as c, c.stream("POST", PROXY + ROUTES[route], json=body, headers=hdrs) as r:
        buf = b""
        try:
            for part in r.iter_bytes():
                buf += part
        except httpx.TransportError as e:  # the proxy cut the stream
            transport_error = f"{type(e).__name__}: {e}"
        text = buf.decode(errors="replace")
    out = {
        "status": r.status_code,
        "transport_error": transport_error,
        "headers": {
            k: v
            for k, v in r.headers.items()
            if k.startswith(("x-keyconnect", "retry-after", "x-litellm-model", "content-type"))
        },
        "text": text[:600],
    }
    if stream and r.status_code == 200:
        out["events"] = _events(text)
    else:
        try:
            out["json"] = json.loads(text)
        except ValueError:
            pass
    return out


def summarise_ok(route: str, resp: dict) -> dict:
    """What the client sees as answer content for a non-streamed 200."""
    j = resp.get("json") or {}
    if route == "responses":
        return {"resp_status": j.get("status"), "output_len": len(j.get("output") or []), "error": j.get("error")}
    if route == "messages":
        return {"content_len": len(j.get("content") or []), "stop_reason": j.get("stop_reason")}
    ch = (j.get("choices") or [{}])[0] if j.get("choices") else None
    return {
        "choices_len": len(j.get("choices") or []),
        "content": (ch or {}).get("message", {}).get("content"),
        "finish_reason": (ch or {}).get("finish_reason"),
    }


# --- upstream answers with no output items (2.14), per upstream dialect -------------------------------------
def empty_json(dialect: str, model: str) -> dict:
    if dialect == "responses":
        return {
            "id": "resp_empty",
            "object": "response",
            "created_at": 1763390000,
            "status": "completed",
            "model": model,
            "output": [],
            "usage": {"input_tokens": 10, "output_tokens": 0, "total_tokens": 10},
        }
    if dialect == "anthropic":
        return {
            "id": "msg_empty",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 0},
        }
    return {
        "id": "chatcmpl-empty",
        "object": "chat.completion",
        "created": 1763390000,
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": None}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 0, "total_tokens": 10},
    }


def empty_sse(dialect: str, model: str) -> list[dict]:
    if dialect == "responses":
        resp = {"id": "resp_empty", "object": "response", "created_at": 1763390000, "model": model, "output": []}
        return [
            {
                "event": "response.created",
                "data": {
                    "type": "response.created",
                    "sequence_number": 0,
                    "response": {**resp, "status": "in_progress", "usage": None},
                },
            },
            {
                "event": "response.completed",
                "data": {
                    "type": "response.completed",
                    "sequence_number": 1,
                    "response": {
                        **resp,
                        "status": "completed",
                        "usage": {"input_tokens": 10, "output_tokens": 0, "total_tokens": 10},
                    },
                },
            },
        ]
    if dialect == "anthropic":
        return [
            {
                "event": "message_start",
                "data": {
                    "type": "message_start",
                    "message": {
                        "id": "msg_empty",
                        "type": "message",
                        "role": "assistant",
                        "model": model,
                        "content": [],
                        "usage": {"input_tokens": 10, "output_tokens": 0},
                    },
                },
            },
            {
                "event": "message_delta",
                "data": {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 0}},
            },
            {"event": "message_stop", "data": {"type": "message_stop"}},
        ]
    base = {"id": "chatcmpl-empty", "object": "chat.completion.chunk", "created": 1763390000, "model": model}
    return [
        {"data": {**base, "choices": [{"index": 0, "delta": {"role": "assistant"}}]}},
        {
            "data": {
                **base,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 0, "total_tokens": 10},
            }
        },
        {"data": "[DONE]"},
    ]


def upstream_dialect(route: str, target: str) -> str:
    """Observed in the 2.7 captures: anthropic targets always get /v1/messages; openai/gpt-5.1 gets /v1/responses
    from /v1/responses and /v1/messages, /v1/chat/completions from /v1/chat/completions."""
    if target == "anthropic":
        return "anthropic"
    return "chat" if route == "chat" else "responses"
