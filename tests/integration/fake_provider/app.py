"""Fake upstream provider for L2 tests: OpenAI Chat, OpenAI Responses and Anthropic Messages.

Control per model with POST /_control: {"model", "status", "delay_ms", "headers", "body", "sse", "times",
"fail_every"}.
`sse` is a recorded stream, a list of {"event", "data"}, replayed as-is for streamed requests.
`times` (default unlimited) limits how many requests the rule answers; then the default 200 applies.
`by_path` ({path: {status, body, sse}}) answers per upstream path (the faux round-trip suite renders one script in
every wire format; the path LiteLLM picks decides which one is sent). `queue` (a list of rules) answers one request
per entry in order; the last entry stays.
`claude_code_only: true` reproduces Anthropic's live answer for a model served on a Claude subscription only to Claude
Code: a `/v1/messages` request whose first system block (after a billing-header block) is not Claude Code's identity
line gets 429 `rate_limit_error` "Error" with no `anthropic-ratelimit-unified-*` headers.
`require_header: "x-opencode-session"` refuses a request without that header as OpenCode does (400 `MissingSessionID`);
no other session header will do.
Port 9001 is the same provider with a bad line: `drop: n` closes the next n connections of the model without a byte.
GET /_requests returns every request received (path, headers, body), also to unknown paths (answered 404); POST
/_reset clears rules and log.
"""

import asyncio
import contextlib
import json
import time
import uuid

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse


async def _bad_line(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        head = await reader.readuntil(b"\r\n\r\n")
        size = next((int(x.split(b":")[1]) for x in head.split(b"\r\n") if x.lower().startswith(b"content-length:")), 0)
        body = await reader.readexactly(size)
        rule = _rule_for(json.loads(body or b"{}").get("model", "")) or {}
        if rule.get("drop", 0) > 0:
            rule["drop"] -= 1
            return
        head = b"\r\n".join(x for x in head.split(b"\r\n") if not x.lower().startswith(b"connection:"))
        up_reader, up = await asyncio.open_connection("127.0.0.1", 9000)
        up.write(head[:-2] + b"Connection: close\r\n\r\n" + body)
        while chunk := await up_reader.read(65536):
            writer.write(chunk)
            await writer.drain()
        up.close()
    finally:
        writer.close()


@contextlib.asynccontextmanager
async def _lifespan(_: FastAPI):
    server = None
    with contextlib.suppress(OSError):  # unit tests serve several of these on one machine
        server = await asyncio.start_server(_bad_line, port=9001)
    yield
    if server is not None:
        server.close()


app = FastAPI(lifespan=_lifespan)
RULES: dict[str, dict] = {}
LOG: list[dict] = []


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/_control")
async def control(rule: dict):
    RULES[rule.get("model", "*")] = rule
    return {"ok": True}


@app.post("/_reset")
def reset():
    RULES.clear()
    LOG.clear()
    return {"ok": True}


@app.get("/_requests")
def requests_log():
    return LOG


@app.get("/_map/{until}")
async def delayed_map(until: float):
    """The served model map, held until epoch second `until` (a keyconnect-api slow at stack start, 3.89)."""
    await asyncio.sleep(max(0.0, until - time.time()))
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.get("http://keyconnect-api:8000/internal/model-cost-map.json")
    return JSONResponse(r.json(), r.status_code)


def _rule_for(model: str) -> dict | None:
    rule = RULES.get(model) or RULES.get("*")
    if rule is None:
        return None
    if "times" in rule:
        if rule["times"] <= 0:
            return None
        rule["times"] -= 1
    if rule.get("queue"):
        queue = rule["queue"]
        return queue.pop(0) if len(queue) > 1 else queue[0]
    return rule


CLAUDE_CODE_IDENTITY = "You are Claude Code, Anthropic's official CLI for Claude."


def _claude_code_first(body: dict) -> bool:
    system = body.get("system")
    blocks = [{"text": system}] if isinstance(system, str) else system if isinstance(system, list) else []
    texts = [str(b.get("text") or "") for b in blocks if isinstance(b, dict)]
    texts = [t for t in texts if not t.startswith("x-anthropic-billing-header:")]
    return bool(texts) and texts[0].strip() == CLAUDE_CODE_IDENTITY


def _for_path(rule: dict, path: str) -> dict:
    """The rule with its `by_path` entry for `path` applied."""
    return {**rule, **(rule.get("by_path") or {}).get(path, {})}


async def _apply(request: Request, dialect: str):
    body = await request.json()
    LOG.append({"path": request.url.path, "headers": dict(request.headers), "body": body, "at": time.time()})
    rule = _for_path(_rule_for(body.get("model", "")) or {}, request.url.path)
    if rule.get("delay_ms"):
        await asyncio.sleep(rule["delay_ms"] / 1000)
    headers = rule.get("headers", {})
    status = rule.get("status", 200)
    if rule.get("claude_code_only") and dialect == "anthropic" and not _claude_code_first(body):
        error = {"type": "error", "error": {"type": "rate_limit_error", "message": "Error"}}
        return JSONResponse(error, 429, {"request-id": f"req_{uuid.uuid4().hex[:12]}"})
    if rule.get("require_header") and not request.headers.get(rule["require_header"]):
        error = {"type": "MissingSessionID", "message": f"{rule['require_header']} header is required"}
        return JSONResponse({"type": "error", "error": error}, 400)
    if rule.get("fail_every"):  # every n-th request of the rule fails with 500 (perf mixes, e.g. 20 = 5%)
        rule["_n"] = rule.get("_n", 0) + 1
        if rule["_n"] % rule["fail_every"] == 0:
            status = 500
    if status != 200:
        return JSONResponse(
            rule.get("body") or {"error": {"message": f"fake {status}", "type": "fake"}}, status, headers
        )
    text = rule.get("text", "fake answer")
    if body.get("stream") and rule.get("sse"):
        return StreamingResponse(_replay(rule["sse"]), media_type="text/event-stream", headers=headers)
    if body.get("stream"):
        return StreamingResponse(_stream(dialect, body, text), media_type="text/event-stream", headers=headers)
    return JSONResponse(rule.get("body") or _answer(dialect, body, text), 200, headers)


def _answer(dialect: str, body: dict, text: str) -> dict:
    model = body.get("model", "fake")
    if dialect == "anthropic":
        return {
            "id": f"msg_{uuid.uuid4().hex}",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }
    if dialect == "responses":
        return {
            "id": f"resp_{uuid.uuid4().hex}",
            "object": "response",
            "created_at": int(time.time()),
            "status": "completed",
            "model": model,
            "output": [
                {
                    "type": "message",
                    "id": f"msg_{uuid.uuid4().hex}",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "output_text", "text": text, "annotations": []}],
                }
            ],
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        }
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


async def _replay(events: list[dict]):
    for e in events:
        if "sleep_ms" in e:  # {"sleep_ms": n}: pause the stream (timeouts, open streams with no tokens)
            await asyncio.sleep(e["sleep_ms"] / 1000)
            continue
        if e.get("reset"):  # {"reset": true}: drop the connection mid-stream (connection reset)
            raise ConnectionResetError("fake provider: connection reset")
        prefix = f"event: {e['event']}\n" if e.get("event") else ""
        data = e["data"] if isinstance(e["data"], str) else json.dumps(e["data"])
        yield f"{prefix}data: {data}\n\n"


async def _stream(dialect: str, body: dict, text: str):
    model = body.get("model", "fake")
    if dialect == "anthropic":
        mid = f"msg_{uuid.uuid4().hex}"
        events = [
            (
                "message_start",
                {
                    "type": "message_start",
                    "message": {
                        "id": mid,
                        "type": "message",
                        "role": "assistant",
                        "model": model,
                        "content": [],
                        "usage": {"input_tokens": 10, "output_tokens": 0},
                    },
                },
            ),
            (
                "content_block_start",
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            ),
            (
                "content_block_delta",
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
            ),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            (
                "message_delta",
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 5}},
            ),
            ("message_stop", {"type": "message_stop"}),
        ]
        for name, data in events:
            yield f"event: {name}\ndata: {json.dumps(data)}\n\n"
        return
    if dialect == "responses":
        part = {"type": "output_text", "text": text, "annotations": []}
        item = {"id": "msg_1", "type": "message", "role": "assistant", "status": "completed", "content": [part]}
        usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
        answer = {
            "id": f"resp_{uuid.uuid4().hex}",
            "object": "response",
            "created_at": int(time.time()),
            "model": model,
        }
        at, place = {"output_index": 0}, {"output_index": 0, "content_index": 0, "item_id": "msg_1"}
        opened = {**answer, "status": "in_progress", "output": []}
        for name, data in (
            ("created", {"response": opened}),
            ("output_item.added", {**at, "item": {**item, "status": "in_progress", "content": []}}),
            ("content_part.added", {**place, "part": {**part, "text": ""}}),
            ("output_text.delta", {**place, "delta": text}),
            ("output_text.done", {**place, "text": text}),
            ("content_part.done", {**place, "part": part}),
            ("output_item.done", {**at, "item": item}),
            ("completed", {"response": {**answer, "status": "completed", "output": [item], "usage": usage}}),
        ):
            yield f"event: response.{name}\ndata: {json.dumps({'type': f'response.{name}', **data})}\n\n"
        return
    cid = f"chatcmpl-{uuid.uuid4().hex}"
    base = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": model}
    first = {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}}]}
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    last = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": usage}
    yield f"data: {json.dumps(first)}\n\n"
    yield f"data: {json.dumps(last)}\n\n"
    yield "data: [DONE]\n\n"


@app.get("/v1/models")
async def models(request: Request):
    """OpenAI-style model list (generated providers on an entered endpoint list their models here)."""
    LOG.append({"path": request.url.path, "headers": dict(request.headers), "body": None, "at": time.time()})
    return JSONResponse({"object": "list", "data": [{"id": "fake-chat", "object": "model"}]})


@app.post("/v1/chat/completions")
async def chat(request: Request):
    return await _apply(request, "chat")


@app.post("/v1/responses")
async def responses(request: Request):
    return await _apply(request, "responses")


@app.post("/v1/messages")
@app.post("/anthropic/v1/messages")  # DeepSeek's Anthropic endpoint (LiteLLM `deepseek/*` on /v1/messages)
async def messages(request: Request):
    return await _apply(request, "anthropic")


# Google Code Assist (`kc_gemini_code_assist`): body {"model", "project", "request"}, answers wrapped in
# {"response": ...}. The thought part carries `thoughtSignature` "SIG-<model>" so tests can follow it.
def _gemini(model: str, *parts: dict, finish: str | None = "STOP") -> dict:
    cand: dict = {"content": {"role": "model", "parts": list(parts)}, "index": 0}
    if finish:
        cand["finishReason"] = finish
    usage = {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 15}
    return {"response": {"candidates": [cand], "usageMetadata": usage, "modelVersion": model}}


@app.post("/v1internal:loadCodeAssist")
async def code_assist_load(request: Request):
    LOG.append({"path": request.url.path, "headers": dict(request.headers), "body": await request.json()})
    return {"cloudaicompanionProject": "fake-project"}


@app.post("/v1internal:generateContent")
@app.post("/v1internal:streamGenerateContent")
async def code_assist(request: Request):
    body = await request.json()
    LOG.append({"path": request.url.path, "headers": dict(request.headers), "body": body, "at": time.time()})
    model = body.get("model", "")
    rule = _for_path(_rule_for(model) or {}, request.url.path)
    status = rule.get("status", 200)
    if status != 200:
        return JSONResponse(rule.get("body") or {"error": {"code": status, "message": f"fake {status}"}}, status)
    if request.url.path.endswith(":streamGenerateContent") and rule.get("sse"):
        return StreamingResponse(_replay(rule["sse"]), media_type="text/event-stream")
    if request.url.path.endswith(":generateContent") and rule.get("body"):
        return JSONResponse(rule["body"])
    thought = {"text": "thinking", "thought": True, "thoughtSignature": f"SIG-{model}"}
    text = rule.get("text", "fake answer")
    if request.url.path.endswith(":streamGenerateContent"):
        events = [_gemini(model, thought, finish=None), _gemini(model, {"text": text})]
        sse = "".join(f"data: {json.dumps(e)}\r\n\r\n" for e in events)
        return StreamingResponse(iter([sse]), media_type="text/event-stream")
    return _gemini(model, thought, {"text": text})


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def unknown(path: str, request: Request):
    """Any other path: logged (the round-trip suite's host guard accounts for every request), answered 404."""
    raw = await request.body()
    try:
        body = json.loads(raw) if raw else None
    except ValueError:
        body = raw.decode(errors="replace")
    LOG.append({"path": request.url.path, "headers": dict(request.headers), "body": body, "at": time.time()})
    return JSONResponse({"error": {"message": f"fake provider: no route {request.url.path}"}}, 404)
