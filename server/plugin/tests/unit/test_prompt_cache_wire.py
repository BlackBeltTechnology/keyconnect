"""Prompt caching on every provider, on the wire (L1, no stack; change prompt-caching-all-providers): LiteLLM's SDK
with the plugin's callback against the in-process fake provider (Code Assist: the module's transport seam). Each case
pins what the upstream must receive for its cache to work: OpenRouter Anthropic models a top-level `cache_control`
(2.1), Copilot Claude models `copilot_cache_control` on chat messages (2.1), ChatGPT the `prompt_cache_key` as its
`session_id` on every turn (2.2), Code Assist a stable `session_id` per conversation (2.3). Anthropic's own API is
in test_compat_wire.py."""

import json

import httpx
import litellm
import pytest
from keyconnect_plugin import gemini_code_assist as gca
from keyconnect_plugin.compat import prompt_cache
from keyconnect_plugin.hooks import KeyConnectHandler

CACHE = {"type": "ephemeral"}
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
    except AttributeError:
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


@pytest.mark.parametrize("dialect", ["responses", "chat"])
async def test_chatgpt_session_id_is_the_prompt_cache_key_on_every_turn(plugin, fake, dialect):
    """D3: LiteLLM's ChatGPT path sends `prompt_cache_key` as the `session_id` header but filters it out of the body;
    pi and the Codex CLI send both, so the plugin restores the body field. Without them each turn gets a fresh
    session and may miss the previous turn's cache."""
    for _ in range(2):
        await ask(dialect, "chatgpt/gpt-5", api_base=f"{fake}/v1", prompt_cache_key="s-1", **CHATGPT)
    got = upstream(fake, "/v1/responses")
    assert [h.get("session_id") for _, h in got] == ["s-1", "s-1"]
    assert [b.get("prompt_cache_key") for b, _ in got] == ["s-1", "s-1"]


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
async def test_code_assist_session_id_is_stable_per_conversation(plugin, code_assist, stream):
    """Code Assist caches implicitly per `request.session_id` (the Gemini CLI sends one GUID per session); without
    it each turn starts cold. Same conversation key -> same id, another conversation -> another id."""
    model = f"{gca.PROVIDER}/gemini-2.5-pro"
    for key in ("s-1", "s-1", "s-2"):
        msgs = [{"role": "user", "content": "hi"}]
        psr = {"headers": {"session-id": key}}  # pi's session header as the proxy hands it on
        r = await litellm.acompletion(model=model, messages=msgs, stream=stream, proxy_server_request=psr, **GEMINI)
        if stream:
            async for _ in r:
                pass
    ids = [c["request"].get("session_id") for c in code_assist.calls]
    assert ids[0] and ids[0] == ids[1] != ids[2], ids
    assert all(c["project"] == "proj-1" for c in code_assist.calls)
