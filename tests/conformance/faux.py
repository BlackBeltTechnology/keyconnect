"""Faux round-trip core: pi-ai faux scripts rendered as provider wire formats for the fake provider, and the checks
that pi received what the provider sent and the provider received what pi sent.

A script turn is a pi-ai `AssistantMessage` built by pi-ai's faux helpers (`faux_script.mjs`): text, thinking
(`thinkingSignature`, `redacted`) and toolCall blocks, a stop reason and usage. `render(turn, wire)` writes it as
the provider would send it, streamed (`sse`, replayed by the fake) and not streamed (`body`):

- `anthropic`: Messages (`/v1/messages`; DeepSeek's Anthropic endpoint `/anthropic/v1/messages`)
- `responses`: OpenAI Responses (`/v1/responses`)
- `chat`: Chat Completions with `reasoning_content` (DeepSeek, Kimi; OpenAI chat has no reasoning field)
- `gemini`: Code Assist (`/v1internal:generateContent`, `:streamGenerateContent`, answers in `{"response"}`)

A wire carries what its provider can send: thinking signatures on Anthropic (signature, redacted `data`), Responses
(`encrypted_content`) and Gemini (`thoughtSignature`); no signature and no redacted block on chat. `provider_view`
is the script as the wire carries it; `check_received` compares pi's message (or, non-streamed, the client dialect's
raw answer) with it; `check_sent` compares what pi sent with what reached the fake. `CARRIAGE` lists the documented
limits of a client dialect (with the spec text that documents them); nothing else may differ.
"""

import json
from dataclasses import dataclass, field
from typing import Any

CHUNK = 4000  # characters per delta of long texts and arguments

# upstream paths the fake serves per wire (the family's deployment and pi's dialect decide which one LiteLLM uses)
PATHS = {
    "anthropic": ["/v1/messages", "/anthropic/v1/messages"],
    "responses": ["/v1/responses"],
    "chat": ["/v1/chat/completions"],
    "gemini": ["/v1internal:generateContent", "/v1internal:streamGenerateContent"],
}
DIALECTS = ("anthropic-messages", "openai-responses", "openai-completions")
CHAT_REASONING = {"deepseek", "kimi"}  # chat providers that send `reasoning_content`

# Documented limits: (client dialect, what) -> where the spec documents it. The check then asserts the item on the
# raw wire instead of in pi's message (KeyConnect sent it, pi's dialect parser has no field for it).
CARRIAGE = {
    ("openai-completions", "signature"): (
        "pi's openai-completions keeps the reasoning field name, not a signature; KeyConnect's chat answer carries "
        "it in `thinking_blocks` (spec: Chat completions as a documented fallback)"
    ),
    ("openai-completions", "redacted"): "as signature: redacted data rides in `thinking_blocks` on the chat wire",
}


def chunks(text: str, size: int = CHUNK) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]


def stop_of(turn: dict) -> str:
    return turn["stopReason"]


def blocks(turn: dict) -> list[dict]:
    return turn["content"]


def usage(turn: dict) -> tuple[int, int]:
    return turn["usage"]["input"], turn["usage"]["output"]


# ---------------------------------------------------------------- wire renderers


def _anthropic_blocks(turn: dict) -> list[dict]:
    out = []
    for b in blocks(turn):
        if b["type"] == "text":
            out.append({"type": "text", "text": b["text"]})
        elif b["type"] == "thinking" and b.get("redacted"):
            out.append({"type": "redacted_thinking", "data": b["thinkingSignature"]})
        elif b["type"] == "thinking":
            out.append({"type": "thinking", "thinking": b["thinking"], "signature": b.get("thinkingSignature", "")})
        elif b["type"] == "toolCall":
            out.append({"type": "tool_use", "id": b["id"], "name": b["name"], "input": b["arguments"]})
        else:  # a raw provider block (unrepresentable-item scenarios)
            out.append(b["raw"]["anthropic"])
    return out


ANTHROPIC_STOP = {"stop": "end_turn", "toolUse": "tool_use", "length": "max_tokens"}


def anthropic_body(turn: dict, model: str) -> dict:
    i, o = usage(turn)
    return {
        "id": "msg_faux",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": _anthropic_blocks(turn),
        "stop_reason": ANTHROPIC_STOP[stop_of(turn)],
        "stop_sequence": None,
        "usage": {"input_tokens": i, "output_tokens": o},
    }


def anthropic_sse(turn: dict, model: str, fault: str | None = None) -> list[dict]:
    i, o = usage(turn)
    start = {**anthropic_body(turn, model), "content": [], "stop_reason": None}
    start["usage"] = {"input_tokens": i, "output_tokens": 1}
    out: list[dict] = [{"event": "message_start", "data": {"type": "message_start", "message": start}}]
    content = _anthropic_blocks(turn)
    for n, b in enumerate(content):
        if b["type"] == "thinking":
            first: dict = {"type": "thinking", "thinking": "", "signature": ""}
            deltas = [{"type": "thinking_delta", "thinking": c} for c in chunks(b["thinking"])]
            deltas.append({"type": "signature_delta", "signature": b["signature"]})
        elif b["type"] == "text":
            first, deltas = {"type": "text", "text": ""}, [{"type": "text_delta", "text": c} for c in chunks(b["text"])]
        elif b["type"] == "tool_use":
            first = {**b, "input": {}}
            deltas = [{"type": "input_json_delta", "partial_json": c} for c in chunks(json.dumps(b["input"]))]
        else:  # redacted_thinking and raw blocks arrive whole
            first, deltas = b, []
        last = n == len(content) - 1
        out.append(
            {
                "event": "content_block_start",
                "data": {"type": "content_block_start", "index": n, "content_block": first},
            }
        )
        for d in deltas:
            out.append(
                {"event": "content_block_delta", "data": {"type": "content_block_delta", "index": n, "delta": d}}
            )
            if fault == "cut" and last:
                return out  # the connection ends inside the last block
        if fault == "cut" and last:
            return out
        out.append({"event": "content_block_stop", "data": {"type": "content_block_stop", "index": n}})
        if fault == "error" and n == 0:
            err = {"type": "error", "error": {"type": "overloaded_error", "message": FAULT_MESSAGE}}
            return [*out, {"event": "error", "data": err}]
    delta = {"type": "message_delta", "delta": {"stop_reason": ANTHROPIC_STOP[stop_of(turn)]}}
    delta["usage"] = {"output_tokens": o}
    return [
        *out,
        {"event": "message_delta", "data": delta},
        {"event": "message_stop", "data": {"type": "message_stop"}},
    ]


FAULT_MESSAGE = "faux upstream failure mid-stream"


def _responses_items(turn: dict) -> list[dict]:
    items = []
    for n, b in enumerate(blocks(turn)):
        if b["type"] == "text":
            items.append(
                {
                    "type": "message",
                    "id": f"msg_{n}",
                    "status": "completed",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": b["text"], "annotations": []}],
                }
            )
        elif b["type"] == "thinking":
            summary = (
                [] if b.get("redacted") or not b["thinking"] else [{"type": "summary_text", "text": b["thinking"]}]
            )
            items.append(
                {"type": "reasoning", "id": f"rs_{n}", "summary": summary}
                | ({"encrypted_content": b["thinkingSignature"]} if b.get("thinkingSignature") else {})
            )
        elif b["type"] == "toolCall":
            items.append(
                {
                    "type": "function_call",
                    "id": f"fc_{n}",
                    "call_id": b["id"],
                    "name": b["name"],
                    "arguments": json.dumps(b["arguments"]),
                    "status": "completed",
                }
            )
        else:
            items.append(b["raw"]["responses"])
    return items


def _responses_usage(turn: dict) -> dict:
    i, o = usage(turn)
    return {
        "input_tokens": i,
        "output_tokens": o,
        "total_tokens": i + o,
        "input_tokens_details": {"cached_tokens": 0},
        "output_tokens_details": {"reasoning_tokens": 0},
    }


def responses_body(turn: dict, model: str) -> dict:
    length = stop_of(turn) == "length"
    return {
        "id": "resp_faux",
        "object": "response",
        "created_at": 1763390000,
        "status": "incomplete" if length else "completed",
        "incomplete_details": {"reason": "max_output_tokens"} if length else None,
        "model": model,
        "output": _responses_items(turn),
        "usage": _responses_usage(turn),
    }


def _partial(item: dict) -> dict:
    if item["type"] == "message":
        return {**item, "status": "in_progress", "content": []}
    if item["type"] == "reasoning":
        return {**item, "summary": []}
    if item["type"] == "function_call":
        return {**item, "status": "in_progress", "arguments": ""}
    return item


def responses_sse(turn: dict, model: str, fault: str | None = None) -> list[dict]:
    body = responses_body(turn, model)
    head = {**body, "status": "in_progress", "output": [], "usage": None, "incomplete_details": None}
    ev: list[dict] = [
        {"type": "response.created", "response": head},
        {"type": "response.in_progress", "response": head},
    ]
    items = body["output"]
    for n, item in enumerate(items):
        last = n == len(items) - 1
        ev.append({"type": "response.output_item.added", "output_index": n, "item": _partial(item)})
        deltas: list[dict] = []
        ends: list[dict] = []
        if item["type"] == "message":
            text = item["content"][0]["text"]
            part = {"type": "output_text", "text": "", "annotations": []}
            ev.append(
                {
                    "type": "response.content_part.added",
                    "output_index": n,
                    "item_id": item["id"],
                    "content_index": 0,
                    "part": part,
                }
            )
            deltas = [
                {
                    "type": "response.output_text.delta",
                    "output_index": n,
                    "item_id": item["id"],
                    "content_index": 0,
                    "delta": c,
                }
                for c in chunks(text)
            ]
            ends = [
                {
                    "type": "response.output_text.done",
                    "output_index": n,
                    "item_id": item["id"],
                    "content_index": 0,
                    "text": text,
                },
                {
                    "type": "response.content_part.done",
                    "output_index": n,
                    "item_id": item["id"],
                    "content_index": 0,
                    "part": item["content"][0],
                },
            ]
        elif item["type"] == "reasoning":
            for s, part in enumerate(item["summary"]):
                base = {"output_index": n, "item_id": item["id"], "summary_index": s}
                ev.append(
                    {
                        "type": "response.reasoning_summary_part.added",
                        **base,
                        "part": {"type": "summary_text", "text": ""},
                    }
                )
                deltas += [
                    {"type": "response.reasoning_summary_text.delta", **base, "delta": c} for c in chunks(part["text"])
                ]
                ends += [
                    {"type": "response.reasoning_summary_text.done", **base, "text": part["text"]},
                    {"type": "response.reasoning_summary_part.done", **base, "part": part},
                ]
        elif item["type"] == "function_call":
            base = {"output_index": n, "item_id": item["id"]}
            deltas = [
                {"type": "response.function_call_arguments.delta", **base, "delta": c}
                for c in chunks(item["arguments"])
            ]
            ends = [{"type": "response.function_call_arguments.done", **base, "arguments": item["arguments"]}]
        for d in deltas:
            ev.append(d)
            if fault == "cut" and last:
                return _numbered(ev)
        if fault == "cut" and last:
            return _numbered(ev)
        ev += ends
        ev.append({"type": "response.output_item.done", "output_index": n, "item": item})
        if fault == "error" and n == 0:
            failed = {**head, "status": "failed", "error": {"code": "server_error", "message": FAULT_MESSAGE}}
            return _numbered([*ev, {"type": "response.failed", "response": failed}])
    kind = "response.incomplete" if body["status"] == "incomplete" else "response.completed"
    ev.append({"type": kind, "response": body})
    return _numbered(ev)


def _numbered(events: list[dict]) -> list[dict]:
    return [{"event": e["type"], "data": {**e, "sequence_number": n}} for n, e in enumerate(events)]


CHAT_FINISH = {"stop": "stop", "toolUse": "tool_calls", "length": "length"}


def _chat_parts(turn: dict, family: str) -> tuple[str, str, list[dict]]:
    reasoning = (
        "".join(b["thinking"] for b in blocks(turn) if b["type"] == "thinking" and not b.get("redacted"))
        if family in CHAT_REASONING
        else ""
    )
    text = "".join(b["text"] for b in blocks(turn) if b["type"] == "text")
    calls = [
        {"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": json.dumps(b["arguments"])}}
        for b in blocks(turn)
        if b["type"] == "toolCall"
    ]
    return reasoning, text, calls


def chat_body(turn: dict, model: str, family: str) -> dict:
    reasoning, text, calls = _chat_parts(turn, family)
    msg: dict = {"role": "assistant", "content": text or None}
    if reasoning:
        msg["reasoning_content"] = reasoning
    if calls:
        msg["tool_calls"] = calls
    i, o = usage(turn)
    return {
        "id": "chatcmpl-faux",
        "object": "chat.completion",
        "created": 1763390000,
        "model": model,
        "choices": [{"index": 0, "message": msg, "finish_reason": CHAT_FINISH[stop_of(turn)]}],
        "usage": {"prompt_tokens": i, "completion_tokens": o, "total_tokens": i + o},
    }


def chat_sse(turn: dict, model: str, family: str, fault: str | None = None) -> list[dict]:
    reasoning, text, calls = _chat_parts(turn, family)
    base = {"id": "chatcmpl-faux", "object": "chat.completion.chunk", "created": 1763390000, "model": model}
    deltas: list[dict] = [{"role": "assistant", "content": ""}]
    deltas += [{"reasoning_content": c} for c in chunks(reasoning)] if reasoning else []
    deltas += [{"content": c} for c in chunks(text)] if text else []
    for n, c in enumerate(calls):
        args = chunks(c["function"]["arguments"])
        fn = {"name": c["function"]["name"], "arguments": args[0]}
        deltas.append({"tool_calls": [{"index": n, "id": c["id"], "type": "function", "function": fn}]})
        deltas += [{"tool_calls": [{"index": n, "function": {"arguments": a}}]} for a in args[1:]]
    out = [{"data": {**base, "choices": [{"index": 0, "delta": d, "finish_reason": None}]}} for d in deltas]
    if fault == "cut":
        return out[: max(2, len(out) - 1)] if len(out) > 2 else out
    if fault == "error":
        return [*out[:2], {"data": {"error": {"message": FAULT_MESSAGE, "type": "server_error", "code": 500}}}]
    i, o = usage(turn)
    last = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": CHAT_FINISH[stop_of(turn)]}]}
    last["usage"] = {"prompt_tokens": i, "completion_tokens": o, "total_tokens": i + o}
    return [*out, {"data": last}, {"data": "[DONE]"}]


def _gemini_parts(turn: dict) -> list[dict]:
    parts = []
    for b in blocks(turn):
        if b["type"] == "text":
            parts.append({"text": b["text"]})
        elif b["type"] == "thinking":
            sig = {"thoughtSignature": b["thinkingSignature"]} if b.get("thinkingSignature") else {}
            parts.append({"text": b["thinking"], "thought": True, **sig})
        elif b["type"] == "toolCall":
            parts.append({"functionCall": {"name": b["name"], "args": b["arguments"]}})
        else:
            parts.append(b["raw"]["gemini"])
    return parts


GEMINI_FINISH = {"stop": "STOP", "toolUse": "STOP", "length": "MAX_TOKENS"}


def _gemini(model: str, parts: list[dict], turn: dict, finish: bool) -> dict:
    cand: dict = {"content": {"role": "model", "parts": parts}, "index": 0}
    if finish:
        cand["finishReason"] = GEMINI_FINISH[stop_of(turn)]
    i, o = usage(turn)
    meta = {"promptTokenCount": i, "candidatesTokenCount": o, "totalTokenCount": i + o}
    return {"response": {"candidates": [cand], "usageMetadata": meta, "modelVersion": model}}


def gemini_body(turn: dict, model: str) -> dict:
    return _gemini(model, _gemini_parts(turn), turn, True)


def gemini_sse(turn: dict, model: str, fault: str | None = None) -> list[dict]:
    parts = _gemini_parts(turn)
    events = []
    for n, p in enumerate(parts):
        last = n == len(parts) - 1
        if "text" in p and not p.get("thought") and len(p["text"]) > CHUNK:
            pieces = [{**p, "text": c} for c in chunks(p["text"])]
        else:
            pieces = [p]
        for k, piece in enumerate(pieces):
            events.append(_gemini(model, [piece], turn, False))
            if fault == "cut" and last and k == 0:
                return [{"data": e} for e in events]
        if fault == "error" and n == 0:
            err = {"error": {"code": 500, "message": FAULT_MESSAGE, "status": "INTERNAL"}}
            return [*({"data": e} for e in events), {"data": err}]
    events.append(_gemini(model, [], turn, True))
    return [{"data": e} for e in events]


def render(turn: dict, wire: str, model: str, family: str, fault: str | None = None) -> dict:
    """The fake provider's per-path answers for one script turn on `wire` (`by_path` rule entries)."""
    if wire == "anthropic":
        r = {"sse": anthropic_sse(turn, model, fault), "body": anthropic_body(turn, model)}
    elif wire == "responses":
        r = {"sse": responses_sse(turn, model, fault), "body": responses_body(turn, model)}
    elif wire == "chat":
        r = {"sse": chat_sse(turn, model, family, fault), "body": chat_body(turn, model, family)}
    else:
        r = {"sse": gemini_sse(turn, model, fault), "body": gemini_body(turn, model)}
    return {p: r for p in PATHS[wire]}


# ---------------------------------------------------------------- what each side holds


@dataclass
class View:
    """Semantic content of one assistant reply: texts, thinking, signatures (thinking signatures and redacted data,
    in order), tool calls (name, args, id), stop reason, usage."""

    texts: list[str] = field(default_factory=list)
    thinking: list[str] = field(default_factory=list)
    signatures: list[str] = field(default_factory=list)
    redacted: list[str] = field(default_factory=list)
    calls: list[tuple[str, Any, str | None]] = field(default_factory=list)
    raw_items: list[str] = field(default_factory=list)
    stop: str = "stop"
    usage: tuple[int, int] = (0, 0)


def provider_view(turn: dict, wire: str, family: str) -> View:
    """The script as `wire` carries it (what the provider sent)."""
    v = View(stop=stop_of(turn), usage=usage(turn))
    for b in blocks(turn):
        if b["type"] == "text":
            v.texts.append(b["text"])
        elif b["type"] == "thinking":
            if wire == "chat":
                if family in CHAT_REASONING and not b.get("redacted"):
                    v.thinking.append(b["thinking"])
                continue
            if b.get("redacted"):
                v.redacted.append(b["thinkingSignature"])
                continue
            v.thinking.append(b["thinking"])
            if b.get("thinkingSignature"):  # LiteLLM's cases include unsigned thinking
                v.signatures.append(b["thinkingSignature"])
        elif b["type"] == "toolCall":
            v.calls.append((b["name"], b["arguments"], None if wire == "gemini" else b["id"]))
        else:
            v.raw_items.append(b["raw"]["name"][wire])
    return v


def pi_view(message: dict, dialect: str) -> View:
    """pi's AssistantMessage as a View (signatures searched by the caller, as their encoding depends on the dialect)."""
    v = View(stop=message["stopReason"], usage=(message["usage"]["input"], message["usage"]["output"]))
    for c in message["content"]:
        if c["type"] == "text":
            v.texts.append(c["text"])
        elif c["type"] == "thinking" and not c.get("redacted"):
            thinking = c["thinking"]
            if dialect == "openai-responses" and not thinking.strip("\n"):
                thinking = ""  # pi appends "\n\n" per reasoning summary part; an empty summary leaves only that
            v.thinking.append(thinking)
        elif c["type"] == "toolCall":
            v.calls.append((c["name"], c["arguments"], c["id"]))
    return v


def _joined(parts: list[str], seps: tuple[str, ...] = ("", "\n\n", "\n")) -> set[str]:
    nonempty = [p for p in parts if p]
    return {s.join(nonempty) for s in seps}


def _order(needles: list[str], hay: str) -> list[str]:
    """Problems when `needles` are not all in `hay` (byte-exact) in this order."""
    problems, at = [], -1
    for n in needles:
        k = hay.find(n, at + 1)
        if k < 0:
            where = "missing" if n not in hay else "out of order"
            problems.append(f"signature {where}: {n[:40]}... ({len(n)} chars)")
        else:
            at = k
    return problems


def check_received(expected: View, message: dict, dialect: str, wire_text: str) -> list[str]:
    """What pi received (`message`, plus `wire_text` = KeyConnect's raw answer to pi) against what the provider sent."""
    return compare(expected, pi_view(message, dialect), json.dumps(message, ensure_ascii=False), dialect, wire_text)


def compare(expected: View, got: View, held: str, dialect: str | None, wire_text: str) -> list[str]:
    """`got` (pi's view, or the raw answer's) against what the provider sent; signatures searched byte-exact in
    `held` (where the client keeps them) or, for a documented dialect limit, in `wire_text`."""
    problems = []
    # blocks may merge on the way (chat has one content and one reasoning field): joined with "", "\n\n" or "\n"
    if not _joined(got.texts) & _joined(expected.texts):
        problems.append(f"text: sent {_short(expected.texts)}, received {_short(got.texts)}")
    if not _joined(got.thinking) & _joined(expected.thinking):
        problems.append(f"thinking: sent {_short(expected.thinking)}, received {_short(got.thinking)}")
    for what, values in (("signature", expected.signatures), ("redacted", expected.redacted)):
        if not values:
            continue
        if (dialect, what) in CARRIAGE:  # documented: pi has no field; KeyConnect's raw answer must still carry them
            problems += [f"{p} (raw answer to pi)" for p in _order(values, _unescaped(wire_text))]
        else:
            problems += [f"{what}: {p}" for p in _order(values, held)]
    want_calls = [(n, a) for n, a, _ in expected.calls]
    got_calls = [(n, a) for n, a, _ in got.calls]
    if got_calls != want_calls:
        problems.append(f"tool calls: sent {_short(want_calls)}, received {_short(got_calls)}")
    for (_, _, want_id), (_, _, got_id) in zip(expected.calls, got.calls, strict=False):
        if want_id is not None and want_id not in got_id:
            problems.append(f"tool call id: sent {want_id}, received {got_id}")
    if got.stop != expected.stop:
        problems.append(f"stop reason: sent {expected.stop}, received {got.stop}")
    if got.usage != expected.usage:
        problems.append(f"usage (input, output): sent {expected.usage}, received {got.usage}")
    return problems


PI_STOP = {
    "end_turn": "stop",
    "tool_use": "toolUse",
    "max_tokens": "length",
    "stop": "stop",
    "tool_calls": "toolUse",
    "length": "length",
}


def client_view(dialect: str, answer: dict) -> View:
    """A non-streamed answer in pi's dialect (as KeyConnect returned it) as a View."""
    v = View()
    if dialect == "anthropic-messages":
        for b in answer["content"]:
            if b["type"] == "text":
                v.texts.append(b["text"])
            elif b["type"] == "thinking":
                v.thinking.append(b["thinking"])
            elif b["type"] == "tool_use":
                v.calls.append((b["name"], b["input"], b["id"]))
        v.stop = PI_STOP[answer["stop_reason"]]
        v.usage = (answer["usage"]["input_tokens"], answer["usage"]["output_tokens"])
    elif dialect == "openai-responses":
        for item in answer["output"]:
            if item["type"] == "message":
                v.texts += [c.get("text", "") for c in item["content"]]
            elif item["type"] == "reasoning":  # summary, else content (pi-ai reads both the same way)
                parts = item.get("summary") or item.get("content") or []
                v.thinking += [s["text"] for s in parts]
            elif item["type"] == "function_call":
                v.calls.append((item["name"], json.loads(item["arguments"] or "{}"), item["call_id"]))
        calls = any(i["type"] == "function_call" for i in answer["output"])
        v.stop = "length" if answer.get("status") == "incomplete" else "toolUse" if calls else "stop"
        v.usage = (answer["usage"]["input_tokens"], answer["usage"]["output_tokens"])
    else:
        msg = answer["choices"][0]["message"]
        v.texts = [msg["content"]] if msg.get("content") else []
        v.thinking = [msg["reasoning_content"]] if msg.get("reasoning_content") else []
        for c in msg.get("tool_calls") or []:
            v.calls.append((c["function"]["name"], json.loads(c["function"]["arguments"] or "{}"), c["id"]))
        v.stop = PI_STOP[answer["choices"][0]["finish_reason"]]
        v.usage = (answer["usage"]["prompt_tokens"], answer["usage"]["completion_tokens"])
    return v


def _unescaped(text: str) -> str:
    """Raw SSE/JSON text with JSON string escapes undone where possible (signatures hold `/`, `+`, `=`)."""
    return text.replace("\\/", "/")


def _short(value: Any, n: int = 160) -> str:
    s = json.dumps(value, ensure_ascii=False)
    return s if len(s) <= n else f"{s[:n]}... ({len(s)} chars)"


# ---------------------------------------------------------------- what pi sent vs what reached the provider


def _leaves(obj: Any, strings: list[str], objects: list[Any]) -> None:
    if isinstance(obj, dict):
        objects.append(obj)
        for v in obj.values():
            _leaves(v, strings, objects)
    elif isinstance(obj, list):
        for v in obj:
            _leaves(v, strings, objects)
    elif isinstance(obj, str):
        strings.append(obj)
        if obj[:1] in "{[":
            try:
                parsed = json.loads(obj)
            except ValueError:
                return
            objects.append(parsed)
            _leaves(parsed, strings, objects)


def _covered(text: str, strings: list[str]) -> bool:
    """`text` is inside one string, or is the concatenation of strings found in document order (blocks pi merged
    that reach the provider separately, e.g. 3 thinking blocks in one reasoning item)."""
    if any(text in s for s in strings):
        return True
    at = 0
    for s in strings:
        if s and text.startswith(s, at):
            at += len(s)
    return at == len(text)


def history_atoms(context: dict, held_signatures: list[str]) -> dict[str, list]:
    """What pi sent in one request, from the context it was given: texts (system, user, tool results, assistant
    text), thinking texts, the signatures pi held (in order) and tool calls (name, args)."""
    atoms: dict[str, list] = {"text": [], "thinking": [], "signature": [], "call": []}
    if context.get("systemPrompt"):
        atoms["text"].append(context["systemPrompt"])
    for m in context["messages"]:
        if m["role"] == "user":
            atoms["text"].append(m["content"] if isinstance(m["content"], str) else m["content"][0]["text"])
        elif m["role"] == "toolResult":
            atoms["text"] += [c["text"] for c in m["content"] if c["type"] == "text"]
        elif m["role"] == "assistant":
            for c in m["content"]:
                if c["type"] == "text" and c["text"]:
                    atoms["text"].append(c["text"])
                elif c["type"] == "thinking" and c["thinking"].strip("\n") and not c.get("redacted"):
                    # pi keeps an empty Responses reasoning summary as "\n\n" (its own separator, no content)
                    atoms["thinking"].append(c["thinking"])
                elif c["type"] == "toolCall":
                    atoms["call"].append((c["name"], c["arguments"]))
    atoms["signature"] = held_signatures
    return atoms


def check_sent(atoms: dict[str, list], upstream_body: dict, skip: dict[str, str]) -> list[str]:
    """Every atom pi sent is in the upstream body (texts as substrings of one string, args as an equal object,
    signatures byte-exact and in order). `skip` names atom kinds a documented limit excludes."""
    strings: list[str] = []
    objects: list[Any] = []
    _leaves(upstream_body, strings, objects)
    problems = []
    for kind in ("text", "thinking"):
        if kind in skip:
            continue
        for t in atoms[kind]:
            if not _covered(t, strings):
                problems.append(f"{kind} pi sent is missing upstream: {_short(t, 80)}")
    if "signature" not in skip:
        problems += [f"upstream {p}" for p in _order(atoms["signature"], json.dumps(upstream_body, ensure_ascii=False))]
    if "call" not in skip:
        for name, args in atoms["call"]:
            if name not in strings:
                problems.append(f"tool call name pi sent is missing upstream: {name}")
            if args and not any(o == args for o in objects):
                problems.append(f"tool call args pi sent are missing or changed upstream: {_short(args, 80)}")
    return problems


def fabricated(upstream_body: Any, held: list[str]) -> list[str]:
    """Gemini `thoughtSignature`s in an upstream request that pi never held (a signature made up on the way, e.g.
    LiteLLM's `skip_thought_signature_validator` placeholder): no signature may be fabricated."""
    found: list[str] = []

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            if isinstance(o.get("thoughtSignature"), str):
                found.append(o["thoughtSignature"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(upstream_body)
    return [f"fabricated thoughtSignature upstream: {_short(s, 60)}" for s in found if s not in held]
