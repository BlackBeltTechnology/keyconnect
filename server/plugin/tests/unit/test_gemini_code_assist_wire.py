"""Code Assist wire bugs found by the faux round-trip suite (docs/build-log/faux-suite.md, GEM-1..5), each with the
exact wire input pi sent: `developer` role (GEM-1), one signature per thought part on `/v1/messages` streams
(GEM-2) and on replay (GEM-3, never a fabricated signature), mid-stream error and cut stream (GEM-4), failover
before the first chunk over `/v1/responses` (GEM-5).

The Code Assist API is a fake (httpx MockTransport on the module's `transport` seam)."""

import asyncio
import base64
import json

import httpx
import litellm
import pytest
from keyconnect_plugin import gemini_code_assist as gca

BASE = "https://cloudcode-pa.test"
MODEL = f"{gca.PROVIDER}/gemini-2.5-pro"
KW = {"api_base": BASE, "api_key": "ya29.token", "extra_body": {"project": "proj-1"}}
USAGE = {"promptTokenCount": 5, "candidatesTokenCount": 2, "totalTokenCount": 7}
DUMMY = base64.b64encode(b"skip_thought_signature_validator").decode()
SIGS = ["EqQBCkgIBhABGAIiQ+sig/0+==", "EqQBCkgIBhABGAIiQ+sig/1+==", "EqQBCkgIBhABGAIiQ+sig/2+=="]


def event(*parts, finish=None):
    cand = {"content": {"role": "model", "parts": list(parts)}, "index": 0}
    if finish:
        cand["finishReason"] = finish
    return {"response": {"candidates": [cand], "usageMetadata": USAGE}}


def thought(n: int) -> dict:
    return {"text": f"thought {n}", "thought": True, "thoughtSignature": SIGS[n]}


CALL = {"functionCall": {"name": "lookup", "args": {"q": "q0"}}}


class Fake:
    """Answers every request with `events` (streamed) or one `answer`; `status` per model id (429 on account A)."""

    def __init__(self):
        self.calls: list[dict] = []
        self.events: list = [event({"text": "Hello"}, finish="STOP")]
        self.status: dict[str, int] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.calls.append(body)
        if status := self.status.get(body["model"]):
            return httpx.Response(status, json={"error": {"code": status, "message": "quota"}})
        if request.url.path.endswith(":streamGenerateContent"):
            sse = "".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\r\n\r\n" for e in self.events)
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json=event(thought(0), {"text": "Hello"}, finish="STOP"))

    def contents(self) -> list[dict]:
        return self.calls[-1]["request"]["contents"]


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(gca, "transport", httpx.MockTransport(f.handler))
    monkeypatch.setattr(
        litellm, "custom_provider_map", [{"provider": gca.PROVIDER, "custom_handler": gca.GeminiCodeAssist()}]
    )
    litellm.utils.custom_llm_setup()
    return f


# ---------------------------------------------------------------- GEM-1


async def test_developer_message_is_the_system_instruction(fake):
    # pi with reasoning sends its system prompt as `developer` (openai-completions); LiteLLM's Gemini dialect turns
    # `developer` into `system` for its own Gemini provider, so the Code Assist provider does the same
    messages = [{"role": "developer", "content": "Be exact. ✓"}, {"role": "user", "content": "hi"}]
    r = await litellm.acompletion(model=MODEL, messages=messages, **KW)
    assert r.choices[0].message.content == "Hello"
    (body,) = fake.calls
    assert "Be exact. ✓" in json.dumps(body["request"], ensure_ascii=False)
    assert "developer" not in json.dumps(body)


async def test_developer_input_over_responses(fake):
    # pi's openai-responses request with reasoning: `input` starts with a developer message
    inp = [
        {"role": "developer", "content": "Be exact. ✓"},
        {"role": "user", "content": [{"type": "input_text", "text": "hi"}]},
    ]
    r = await litellm.aresponses(model=MODEL, input=inp, **KW)
    assert r.output and len(fake.calls) == 1
    assert "Be exact. ✓" in json.dumps(fake.calls[0]["request"], ensure_ascii=False)


# ---------------------------------------------------------------- GEM-2


async def messages_stream(**kw) -> list[dict]:
    stream = await litellm.anthropic.messages.acreate(model=MODEL, max_tokens=100, stream=True, **KW, **kw)
    raw = b""
    async for chunk in stream:
        raw += chunk if isinstance(chunk, bytes) else json.dumps(chunk, default=str).encode()
    return [json.loads(line[5:]) for line in raw.decode().splitlines() if line.startswith("data:")]


async def test_each_thought_part_is_its_own_signed_thinking_block(fake):
    fake.events = [event(thought(0)), event(thought(1)), event(thought(2)), event(CALL), event(finish="STOP")]
    events = await messages_stream(messages=[{"role": "user", "content": "hi"}])
    starts = [e for e in events if e["type"] == "content_block_start"]
    kinds = [e["content_block"]["type"] for e in starts]
    assert kinds == ["thinking", "thinking", "thinking", "tool_use"], kinds
    per_block: dict[int, dict] = {}
    for e in events:
        if e["type"] == "content_block_delta":
            b = per_block.setdefault(e["index"], {"thinking": "", "signatures": []})
            d = e["delta"]
            b["thinking"] += d.get("thinking") or ""
            if d["type"] == "signature_delta":
                b["signatures"].append(d["signature"])
    thinking = [per_block[s["index"]] for s in starts[:3]]
    assert [b["thinking"] for b in thinking] == ["thought 0", "thought 1", "thought 2"]
    assert [b["signatures"] for b in thinking] == [[SIGS[0]], [SIGS[1]], [SIGS[2]]]


async def test_thought_streamed_in_pieces_keeps_its_text_and_signature(fake):
    # a thought may arrive in several unsigned pieces before its signed end
    fake.events = [
        event(thought(0)),
        event({"text": "second ", "thought": True}),
        event({"text": "thought", "thought": True, "thoughtSignature": SIGS[1]}),
        event({"text": "done"}, finish="STOP"),
    ]
    events = await messages_stream(messages=[{"role": "user", "content": "hi"}])
    blocks: list[dict] = []
    for e in events:
        if e["type"] == "content_block_start":
            blocks.append({"type": e["content_block"]["type"], "text": "", "sig": []})
        elif e["type"] == "content_block_delta":
            d = e["delta"]
            blocks[-1]["text"] += d.get("thinking") or d.get("text") or ""
            if d["type"] == "signature_delta":
                blocks[-1]["sig"].append(d["signature"])
    assert blocks == [
        {"type": "thinking", "text": "thought 0", "sig": [SIGS[0]]},
        {"type": "thinking", "text": "second thought", "sig": [SIGS[1]]},
        {"type": "text", "text": "done", "sig": []},
    ]


# ---------------------------------------------------------------- GEM-3


def assert_replayed(contents: list[dict]) -> None:
    model = next(c for c in contents if c["role"] == "model")["parts"]
    thoughts = [p for p in model if p.get("thought")]
    assert [(p["text"], p.get("thoughtSignature")) for p in thoughts] == [
        ("thought 0", SIGS[0]),
        ("thought 1", SIGS[1]),
    ], model
    assert DUMMY not in json.dumps(contents), "fabricated thought signature sent upstream"
    calls = [p for p in model if "function_call" in p or "functionCall" in p]
    assert len(calls) == 1 and "thoughtSignature" not in calls[0], calls


async def test_replayed_signatures_go_back_on_their_thought_parts_over_messages(fake):
    # pi's anthropic-messages turn 2 (faux multiturn): signed thinking blocks before a tool call
    messages = [
        {"role": "user", "content": "Run the case."},
        {
            "role": "assistant",
            "content": [
                {"type": "thinking", "thinking": "thought 0", "signature": SIGS[0]},
                {"type": "thinking", "thinking": "thought 1", "signature": SIGS[1]},
                {"type": "tool_use", "id": "call_0", "name": "lookup", "input": {"q": "q0"}},
            ],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_0", "content": "result one ✓"}]},
    ]
    await litellm.anthropic.messages.acreate(model=MODEL, max_tokens=100, messages=messages, **KW)
    assert_replayed(fake.contents())


async def test_replayed_signatures_go_back_on_their_thought_parts_over_responses(fake):
    # pi's openai-responses turn 2: KeyConnect's reasoning item carries the thinking blocks in `encrypted_content`
    blocks = [{"type": "thinking", "thinking": f"thought {n}", "signature": SIGS[n]} for n in range(2)]
    inp = [
        {"role": "user", "content": [{"type": "input_text", "text": "Run the case."}]},
        {
            "id": "rs_1",
            "type": "reasoning",
            "summary": [{"type": "summary_text", "text": "thought 0thought 1"}],
            "encrypted_content": json.dumps(blocks),
        },
        {"type": "function_call", "id": "fc_1", "call_id": "call_0", "name": "lookup", "arguments": '{"q":"q0"}'},
        {"type": "function_call_output", "call_id": "call_0", "output": "result one ✓"},
    ]
    await litellm.aresponses(model=MODEL, input=inp, **KW)
    assert_replayed(fake.contents())


# ---------------------------------------------------------------- GEM-4


async def drain(**kw) -> str:
    stream = await litellm.acompletion(model=MODEL, messages=[{"role": "user", "content": "hi"}], stream=True, **KW)
    text = ""
    async for chunk in stream:
        if chunk.choices:
            text += chunk.choices[0].delta.content or ""
    return text


async def test_error_event_mid_stream_is_an_error(fake):
    err = {"error": {"code": 500, "message": "faux upstream failure mid-stream", "status": "INTERNAL"}}
    fake.events = [event({"text": "first block"}), err]
    with pytest.raises(Exception, match="faux upstream failure mid-stream"):
        await drain()


async def test_stream_ending_without_finish_reason_is_an_error(fake):
    fake.events = [event({"text": "first block"}), event({"text": "cut in the mid"})]
    with pytest.raises(Exception, match="finishReason"):
        await drain()


async def test_complete_stream_still_ends_normally(fake):
    fake.events = [event({"text": "Hel"}), event({"text": "lo"}, finish="STOP")]
    assert await drain() == "Hello"


# ---------------------------------------------------------------- GEM-5


def deployment(account: str) -> dict:
    params = {"model": f"{gca.PROVIDER}/{account}", "custom_llm_provider": gca.PROVIDER, **KW}
    return {"model_name": "g", "litellm_params": params, "model_info": {"id": account}}


@pytest.mark.parametrize("dialect", ["responses", "chat"])
async def test_429_before_the_first_chunk_fails_over(fake, monkeypatch, dialect):
    # the router reads a chat stream's first chunk itself; over /v1/responses only an error raised by the call does
    # fail over, so the provider opens the stream inside the call (GEM-5)
    monkeypatch.setattr(gca, "_loop", asyncio.get_running_loop())
    fake.status = {"A": 429}
    router = litellm.Router(model_list=[deployment("A"), deployment("B")], num_retries=2)
    tried: set[str] = set()
    while "A" not in tried:  # simple-shuffle: until A came first once (8 runs missed it once in 256)
        fake.calls.clear()
        if dialect == "responses":
            stream = await router.aresponses(model="g", input="hi", stream=True)
            last = None
            async for e in stream:
                last = e
            assert last is not None and getattr(last, "type", None) == "response.completed", last
        else:
            stream = await router.acompletion(model="g", messages=[{"role": "user", "content": "hi"}], stream=True)
            async for _chunk in stream:
                pass
        assert [c["model"] for c in fake.calls][-1] == "B"
        tried |= {c["model"] for c in fake.calls}


async def test_bind_loop_records_the_running_loop(monkeypatch):
    monkeypatch.setattr(gca, "_loop", None)
    gca.bind_loop()
    assert gca._loop is asyncio.get_running_loop()


# ---------------------------------------------------------------- GEM-6


async def test_signed_empty_thought_reaches_messages_clients_with_its_signature_once(fake):
    # generator regression gen-s83392183-151: a signed thought part with empty text, then text. LiteLLM's adapter
    # put the signature in content_block_start and again in signature_delta (pi kept sig+sig)
    import keyconnect_plugin.hooks  # noqa: F401  (installs signature_guard, as in the proxy)

    empty = {"text": "", "thought": True, "thoughtSignature": SIGS[0]}
    fake.events = [event(empty), event({"text": "done"}, finish="STOP")]
    events = await messages_stream(messages=[{"role": "user", "content": "hi"}])
    start = next(e for e in events if e["type"] == "content_block_start")
    assert start["content_block"] == {"type": "thinking", "thinking": "", "signature": ""}
    sigs = [e["delta"]["signature"] for e in events if e.get("delta", {}).get("type") == "signature_delta"]
    assert sigs == [SIGS[0]]
