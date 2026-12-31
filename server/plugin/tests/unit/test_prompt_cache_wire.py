"""Prompt caching on every provider, on the wire (L1, no stack; change prompt-caching-all-providers): LiteLLM's SDK
with the plugin's callback against the in-process fake provider (Code Assist: the module's transport seam). Each case
pins what the upstream must receive for its cache to work: OpenRouter Anthropic models a top-level `cache_control`
(2.1), Copilot Claude models `copilot_cache_control` on chat messages (2.1), and the conversation id wherever
a provider takes one (align-conversation-id): OpenCode, Fireworks, ChatGPT, Code Assist. Anthropic's own API is
in test_compat_wire.py."""

import json
import re
from types import SimpleNamespace

import httpx
import litellm
import pytest
from keyconnect_plugin import gemini_code_assist as gca
from keyconnect_plugin import hooks
from keyconnect_plugin.compat import prompt_cache
from keyconnect_plugin.hooks import KeyConnectHandler

CACHE = {"type": "ephemeral"}
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
SYSTEM = "Be brief."


@pytest.fixture
def plugin(monkeypatch, redis_kc):
    h = KeyConnectHandler()
    h._r = redis_kc
    monkeypatch.setattr(litellm, "callbacks", [h])
    return h


@pytest.fixture
def fake(fake_base):
    httpx.post(f"{fake_base}/_reset", json={}).raise_for_status()
    return fake_base


def upstream(base: str, path: str) -> list[tuple[dict, dict]]:
    return [
        (r["body"], {k.lower(): v for k, v in r["headers"].items()})
        for r in httpx.get(f"{base}/_requests").json()
        if r["path"] == path
    ]


async def ask(dialect: str, model: str, stream: bool = True, **kw):
    if dialect == "responses":
        r = await litellm.aresponses(model=model, input="hi", instructions=SYSTEM, stream=stream, **kw)
    else:
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "hi"}]
        r = await litellm.acompletion(model=model, messages=msgs, stream=stream, **kw)
    if stream:
        async for _ in r:
            pass
    return r


@pytest.mark.parametrize("dialect", ["responses", "chat"])
@pytest.mark.parametrize("stream", [False, True])
async def test_openrouter_anthropic_model_gets_top_level_breakpoint(plugin, fake, dialect, stream):
    try:
        await ask(dialect, "openrouter/anthropic/claude-sonnet-4.5", stream, api_base=f"{fake}/v1", api_key="sk-or-x")
    except (AttributeError, litellm.APIConnectionError):
        pass  # LiteLLM's OpenRouter Responses stream parser rejects the fake's SSE; the upstream body is what counts
    # LiteLLM sends Responses to OpenRouter natively, Chat Completions as they are
    ((body, _),) = upstream(fake, "/v1/responses" if dialect == "responses" else "/v1/chat/completions")
    assert body["cache_control"] == CACHE
    assert json.dumps(body).count("cache_control") == 1  # one breakpoint, OpenRouter moves it


async def test_openrouter_other_model_gets_none(plugin, fake):
    await ask("chat", "openrouter/openai/gpt-5", api_base=f"{fake}/v1", api_key="sk-or-x")
    ((body, _),) = upstream(fake, "/v1/chat/completions")
    assert "cache_control" not in json.dumps(body)


@pytest.fixture
def fake_is_copilot(monkeypatch):
    monkeypatch.setattr(prompt_cache, "COPILOT_DOMAINS", prompt_cache.COPILOT_DOMAINS | {"127.0.0.1"})


@pytest.mark.parametrize("stream", [False, True])
async def test_copilot_claude_gets_copilot_cache_control(plugin, fake, fake_is_copilot, stream):
    await ask("chat", "openai/claude-sonnet-4.5", stream, api_base=f"{fake}/v1", api_key="tid=copilot")
    ((body, _),) = upstream(fake, "/v1/chat/completions")
    assert [m.get("copilot_cache_control") for m in body["messages"]] == [CACHE, CACHE]
    assert "cache_control" not in body


async def test_copilot_gpt_gets_none(plugin, fake, fake_is_copilot):
    await ask("chat", "openai/gpt-5", api_base=f"{fake}/v1", api_key="tid=copilot")
    ((body, _),) = upstream(fake, "/v1/chat/completions")
    assert "cache_control" not in json.dumps(body)


CHATGPT = {"custom_llm_provider": "chatgpt", "api_key": "eyJhbGciOi.chatgpt-access-token.wire"}
PI_SESSION = "18b04321-df8a-f625-d860-d342fd3d600e"


@pytest.fixture
async def settled(plugin, redis_kc, seed, monkeypatch):
    """`await settled(headers, **body)`: the request's fields after the pre-call hook, as the proxy sends them on."""
    monkeypatch.setattr(plugin, "ensure_installed", lambda: None)
    monkeypatch.setattr(plugin, "_start_copy", lambda: None)
    groups = {p: [{"model_name": f"{p}/*", "litellm_params": {"model": f"{p}/*"}}] for p in ("opencode_go", "xai")}
    registry = SimpleNamespace(
        deployments=lambda m: groups.get(m.split("/")[0], []), names=lambda: [f"{p}/*" for p in groups]
    )
    monkeypatch.setattr(hooks, "_router", lambda: SimpleNamespace(registry=lambda: registry))
    await seed.user(redis_kc, "priya", "platform")
    who = SimpleNamespace(metadata={"kc_user": "priya"}, api_key="hashed-key")

    async def run(headers, dialect="chat", **body):
        first = {"input": "hi"} if dialect == "responses" else {"messages": [{"role": "user", "content": "hi"}]}
        data = {**first, "model": "x/y", **body, "proxy_server_request": {"headers": headers}}
        out = await plugin.async_pre_call_hook(who, None, data, "acompletion")
        kept = ("litellm_session_id", "session_id", "prompt_cache_key", "metadata", "litellm_metadata")
        kept += ("reasoning_effort", "reasoning", "thinking", "allowed_openai_params")
        return {k: out[k] for k in kept if out.get(k)}

    return run


@pytest.mark.parametrize("dialect", ["responses", "chat"])
async def test_chatgpt_header_and_body_carry_the_conversation(plugin, fake, settled, dialect):
    """LiteLLM drops ChatGPT's `prompt_cache_key` from the body; pi and the Codex CLI send the same value there and in
    the `session_id` header."""
    for _ in range(2):
        fields = await settled({}, prompt_cache_key="s-1")
        await ask(dialect, "chatgpt/gpt-5", api_base=f"{fake}/v1", **fields, **CHATGPT)
    await ask(dialect, "chatgpt/gpt-5", api_base=f"{fake}/v1", **await settled({"session-id": "s-1"}), **CHATGPT)
    got = upstream(fake, "/v1/responses")
    ids = [h.get("session_id") for _, h in got]
    assert ids[0] == ids[1] and UUID.fullmatch(ids[0]) and UUID.fullmatch(ids[2])
    assert [b.get("prompt_cache_key") for b, _ in got] == [ids[0], ids[0], None]


@pytest.fixture
def sent(monkeypatch):
    """Requests LiteLLM sends to a fixed provider address, answered 400 without network."""
    calls: list[httpx.Request] = []

    async def send(self, request, **_):
        await request.aread()
        calls.append(request)
        return httpx.Response(400, json={"error": {"message": "recorded"}}, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return calls


async def record(dialect, model, stream, **kw):
    with pytest.raises(Exception, match="recorded"):
        if dialect == "messages":
            msgs = [{"role": "user", "content": "hi"}]
            await litellm.anthropic_messages(model=model, messages=msgs, max_tokens=9, stream=stream, **kw)
        else:
            await ask(dialect, model, stream, **kw)


SESSION_HEADERS = [
    ("opencode_go/glm-5.3", {}, "x-opencode-session"),
    ("opencode_go/qwen3.7-max", {}, "x-opencode-session"),  # served over Messages
    ("custom_openai/glm-5.3", {"api_base": "https://opencode.ai/zen/go/v1"}, "x-opencode-session"),
    ("anthropic/claude-haiku-4-5", {"api_base": "https://opencode.ai/zen"}, "x-opencode-session"),
    ("fireworks_ai/accounts/fireworks/models/glm-5", {}, "x-session-affinity"),
]


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("dialect", ["chat", "responses", "messages"])
@pytest.mark.parametrize(("model", "extra", "header"), SESSION_HEADERS)
async def test_litellm_sends_the_conversation(plugin, sent, settled, model, extra, header, dialect, stream):
    """pi names its session in a header LiteLLM ignores; the provider still gets one id per conversation."""
    for session in ("0199-abc", "0199-abc", "0199-other"):
        await record(dialect, model, stream, api_key="sk-x", **extra, **await settled({"session-id": session}))
    ids = [r.headers.get(header) for r in sent if r.method == "POST"]
    assert ids[0] == PI_SESSION
    assert set(ids[: len(ids) // 3 * 2]) == {PI_SESSION} and PI_SESSION not in ids[len(ids) // 3 * 2 :]


@pytest.mark.parametrize("effort", ["none", "low", "high"])
@pytest.mark.parametrize("dialect", ["chat", "responses"])
async def test_the_thinking_level_reaches_a_provider_litellm_lists_without_it(plugin, sent, settled, dialect, effort):
    """LiteLLM's map says GLM thinks, its OpenCode handler refuses `reasoning_effort`; OpenCode takes it."""
    think = {"reasoning": {"effort": effort}} if dialect == "responses" else {"reasoning_effort": effort}
    model = "opencode_go/glm-5.3"
    fields = await settled({}, dialect, model=model, prompt_cache_key="s-1", **think)
    await record(dialect, model, False, api_key="sk-x", **fields)
    assert json.loads(sent[0].content)["reasoning_effort"] == effort


async def test_a_cache_key_the_provider_handler_refuses_is_left_out(plugin, sent, settled):
    model = "opencode_go/claude-haiku-5-5"  # served over Messages, which has no such field
    fields = await settled({}, model=model, prompt_cache_key="s-1", reasoning_effort="low")
    await record("chat", model, False, api_key="sk-x", **fields)
    assert "prompt_cache_key" not in json.loads(sent[0].content)


async def test_a_cache_key_only_the_responses_api_takes_stays(plugin, sent, settled):
    fields = await settled({}, "responses", model="xai/grok-4", prompt_cache_key="s-1")
    assert fields["prompt_cache_key"] == "s-1"
    await record("responses", "xai/grok-4", False, api_key="sk-x", **fields)
    assert json.loads(sent[0].content)["prompt_cache_key"] == "s-1"


async def test_an_id_litellm_made_up_does_not_reach_the_provider(plugin, sent, settled):
    made_up = {"metadata": {"session_id": "g", "litellm_session_id_generated": True}, "litellm_session_id": "g"}
    fields = await settled({"session-id": "0199-abc"}, **made_up)
    await record("chat", "opencode_go/glm-5.3", False, api_key="sk-x", **fields)
    assert sent[0].headers["x-opencode-session"] == PI_SESSION


async def test_a_session_the_client_addressed_to_the_provider_stays(plugin, sent, settled):
    fields = await settled({}, session_id="mine")
    await record("chat", "opencode_go/glm-5.3", False, api_key="sk-x", **fields)
    fields = await settled({"x-session-affinity": "0199-abc"})
    fw, own = "fireworks_ai/accounts/fireworks/models/glm-5", {"x-session-affinity": "0199-abc"}  # as LiteLLM forwards
    await record("chat", fw, False, api_key="sk-x", headers=own, **fields)
    assert sent[0].headers["x-opencode-session"] == "mine"
    assert sent[-1].headers["x-session-affinity"] == "0199-abc"


class CodeAssist:
    def __init__(self):
        self.calls: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(json.loads(request.content))
        usage = {"promptTokenCount": 5, "candidatesTokenCount": 2, "totalTokenCount": 7}
        cand = {"content": {"role": "model", "parts": [{"text": "ok"}]}, "finishReason": "STOP", "index": 0}
        event = {"response": {"candidates": [cand], "usageMetadata": usage}}
        if request.url.path.endswith(":streamGenerateContent"):
            sse = f"data: {json.dumps(event)}\r\n\r\n".encode()
            return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json=event)


@pytest.fixture
def code_assist(monkeypatch):
    fake = CodeAssist()
    monkeypatch.setattr(gca, "transport", httpx.MockTransport(fake.handler))
    monkeypatch.setattr(
        litellm, "custom_provider_map", [{"provider": gca.PROVIDER, "custom_handler": gca.GeminiCodeAssist()}]
    )
    litellm.utils.custom_llm_setup()
    return fake


GEMINI = {
    "api_base": "https://cloudcode-pa.test",
    "api_key": "ya29.token",
    "extra_body": {"project": "proj-1"},
}


@pytest.mark.parametrize("stream", [False, True])
async def test_code_assist_session_id_is_stable_per_conversation(plugin, code_assist, settled, stream):
    """Code Assist caches implicitly per `request.session_id` (the Gemini CLI sends one GUID per session); without
    it each turn starts cold. Same conversation -> same id, another conversation -> another id."""
    model = f"{gca.PROVIDER}/gemini-2.5-pro"
    for key in ("0199-abc", "0199-abc", "0199-other"):
        msgs = [{"role": "user", "content": "hi"}]
        fields = await settled({"session-id": key})  # pi's session header
        r = await litellm.acompletion(model=model, messages=msgs, stream=stream, **fields, **GEMINI)
        if stream:
            async for _ in r:
                pass
    ids = [c["request"].get("session_id") for c in code_assist.calls]
    assert ids[0] == ids[1] == PI_SESSION != ids[2], ids
    assert all(c["project"] == "proj-1" for c in code_assist.calls)
