"""`kc_gemini_code_assist` CustomLLM (Google AI Pro through the Code Assist API): request wrapping, response
unwrapping, streaming, project lookup and thinking signatures round-tripping unchanged (D2).

Driven through `litellm.acompletion` with the provider registered in `custom_provider_map`; the Code Assist
API is a fake (httpx MockTransport on the module's `transport` seam)."""

import json

import httpx
import litellm
import pytest
from keyconnect_plugin import gemini_code_assist as gca

BASE = "https://cloudcode-pa.test"
TOKEN = "ya29.token"
THOUGHT = {"text": "Let me think.", "thought": True, "thoughtSignature": "SIG-1"}
USAGE = {"promptTokenCount": 5, "candidatesTokenCount": 2, "totalTokenCount": 7}


def answer(*parts, finish="STOP"):
    cand = {"content": {"role": "model", "parts": list(parts)}, "index": 0}
    if finish:
        cand["finishReason"] = finish
    return {"candidates": [cand], "usageMetadata": USAGE}


class Fake:
    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.status = 200

    def bodies(self, suffix: str) -> list[dict]:
        return [json.loads(r.content) for r in self.calls if r.url.path.endswith(suffix)]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"code": self.status, "message": "quota"}})
        if path.endswith(":loadCodeAssist"):
            return httpx.Response(200, json={"cloudaicompanionProject": "proj-looked-up"})
        if path.endswith(":streamGenerateContent"):
            events = [
                {"response": answer(THOUGHT, finish=None)},
                {"response": answer({"text": "Hello"}, finish=None)},
                {"response": answer({"text": " world"})},
            ]
            sse = "".join(f"data: {json.dumps(e)}\r\n\r\n" for e in events)
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})
        assert path.endswith(":generateContent"), path
        return httpx.Response(200, json={"response": answer(THOUGHT, {"text": "Hello"}), "traceId": "t"})


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(gca, "transport", httpx.MockTransport(f.handler))
    gca.clear_projects()
    monkeypatch.setattr(
        litellm, "custom_provider_map", [{"provider": gca.PROVIDER, "custom_handler": gca.GeminiCodeAssist()}]
    )
    litellm.utils.custom_llm_setup()
    return f


async def call(messages, project="proj-1", **kw):
    extra = {"extra_body": {"project": project}} if project else {}
    return await litellm.acompletion(
        model=f"{gca.PROVIDER}/gemini-2.5-pro",
        messages=messages,
        api_base=BASE,
        api_key=TOKEN,
        **extra,
        **kw,
    )


HI = [{"role": "user", "content": "hi"}]


async def test_request_is_wrapped_for_code_assist(fake):
    r = await call(HI, max_tokens=50)
    (req,) = fake.calls
    assert str(req.url) == f"{BASE}/v1internal:generateContent"
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    assert "x-goog-api-key" not in req.headers and "key=" not in str(req.url)
    body = json.loads(req.content)
    assert body["model"] == "gemini-2.5-pro" and body["project"] == "proj-1"
    assert body["request"]["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}]
    gen = body["request"]["generationConfig"]
    assert gen.get("maxOutputTokens", gen.get("max_output_tokens")) == 50  # LiteLLM's gemini body
    msg = r.choices[0].message
    assert msg.content == "Hello"
    assert r.usage.prompt_tokens == 5 and r.usage.completion_tokens == 2


async def test_thinking_signature_round_trips_unchanged(fake):
    r = await call(HI)
    msg = r.choices[0].message
    assert msg.reasoning_content == "Let me think."
    assert "SIG-1" in json.dumps(msg.model_dump(), default=str)
    follow = [*HI, msg.model_dump(exclude_none=True), {"role": "user", "content": "and?"}]
    await call(follow)
    sent = fake.bodies(":generateContent")[-1]["request"]["contents"]
    model_parts = next(c for c in sent if c["role"] == "model")["parts"]
    assert any(p.get("thoughtSignature") == "SIG-1" for p in model_parts), model_parts


async def test_streaming_unwraps_every_event(fake):
    stream = await call(HI, stream=True, stream_options={"include_usage": True})
    text, reasoning, finish, sigs, usage = "", "", None, [], None
    async for chunk in stream:
        usage = getattr(chunk, "usage", None) or usage
        if not chunk.choices:
            continue
        d = chunk.choices[0].delta
        text += d.content or ""
        reasoning += getattr(d, "reasoning_content", None) or ""
        sigs += (getattr(d, "provider_specific_fields", None) or {}).get("thought_signatures") or []
        finish = chunk.choices[0].finish_reason or finish
    (req,) = fake.calls
    assert str(req.url) == f"{BASE}/v1internal:streamGenerateContent?alt=sse"
    assert text == "Hello world" and reasoning == "Let me think." and finish == "stop"
    assert sigs == ["SIG-1"]
    assert usage is not None and usage.total_tokens == 7


async def test_project_looked_up_once_when_the_deployment_has_none(fake):
    await call(HI, project=None)
    await call(HI, project=None)
    assert len(fake.bodies(":loadCodeAssist")) == 1
    assert [b["project"] for b in fake.bodies(":generateContent")] == ["proj-looked-up"] * 2


async def test_provider_errors_keep_their_status(fake):
    fake.status = 429
    with pytest.raises(litellm.RateLimitError):
        await call(HI)


async def test_anthropic_messages_thinking_round_trips(fake):
    """`/v1/messages` (Claude Code dialect) on a Gemini account: the thinking block keeps its signature and the
    next turn sends the same `thoughtSignature` upstream."""
    kw = {"model": f"{gca.PROVIDER}/gemini-2.5-pro", "max_tokens": 100, "api_base": BASE, "api_key": TOKEN}
    kw["extra_body"] = {"project": "proj-1"}
    r = await litellm.anthropic.messages.acreate(messages=HI, **kw)
    blocks = r["content"] if isinstance(r, dict) else r.content
    blocks = [b if isinstance(b, dict) else b.model_dump() for b in blocks]
    thinking = next(b for b in blocks if b["type"] == "thinking")
    assert thinking["thinking"] == "Let me think." and thinking["signature"]
    follow = [*HI, {"role": "assistant", "content": blocks}, {"role": "user", "content": "and?"}]
    await litellm.anthropic.messages.acreate(messages=follow, **kw)
    sent = fake.bodies(":generateContent")[-1]["request"]["contents"]
    model_parts = next(c for c in sent if c["role"] == "model")["parts"]
    assert any(p.get("thoughtSignature") == "SIG-1" for p in model_parts), model_parts


async def test_anthropic_messages_stream_keeps_the_signature(fake):
    kw = {"model": f"{gca.PROVIDER}/gemini-2.5-pro", "max_tokens": 100, "api_base": BASE, "api_key": TOKEN}
    stream = await litellm.anthropic.messages.acreate(messages=HI, stream=True, extra_body={"project": "p"}, **kw)
    raw = b""
    async for event in stream:
        raw += event if isinstance(event, bytes) else json.dumps(event, default=str).encode()
    text = raw.decode()
    assert "Let me think." in text and "SIG-1" in text and "Hello" in text


async def test_reasoning_effort_maps_to_thinking_config(fake):
    # conformance request (pi reasoning on a Google AI Pro account): LiteLLM checks a custom provider's params
    # against OpenAI's list, which lacks reasoning_effort for Gemini ids; the gateway allows Gemini's own list
    await call(HI, reasoning_effort="low", allowed_openai_params=gca.openai_params("gemini-2.5-pro"))
    (req,) = fake.calls
    gen = json.loads(req.content)["request"]["generationConfig"]
    assert gen["thinkingConfig"] == {"thinkingBudget": 1024, "includeThoughts": True}


async def test_raw_events_reach_log_post_api_call(fake, monkeypatch):
    # "Output items never omitted": the plugin checks raw Gemini parts LiteLLM's parser drops; it reads the answer
    # body (LiteLLM's transform_response) or wraps the stream parser handed to `log_post_api_call`
    from litellm.integrations.custom_logger import CustomLogger

    seen: list = []

    class Rec(CustomLogger):
        def log_post_api_call(self, kwargs, response_obj, start_time, end_time):
            raw = kwargs.get("original_response")
            if isinstance(raw, str) and raw.startswith("{"):
                seen.append(json.loads(raw))
            elif callable(parse := getattr(raw, "chunk_parser", None)):
                raw.chunk_parser = lambda chunk, _p=parse: (seen.append(chunk), _p(chunk))[1]

    monkeypatch.setattr(litellm, "callbacks", [Rec()])
    await call(HI)
    assert seen and seen[-1]["candidates"][0]["content"]["parts"][0] == THOUGHT
    seen.clear()
    async for _ in await call(HI, stream=True):
        pass
    assert [e["candidates"][0]["content"]["parts"][0] for e in seen] == [THOUGHT, {"text": "Hello"}, {"text": " world"}]
