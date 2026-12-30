"""LiteLLM touchpoint test (protocol-conformance "Routing touchpoint tests", X123 / 4.32): every LiteLLM internal
the plugin relies on (docs/architecture.md section 5) and every `CustomLogger` hook it overrides exists in the
installed LiteLLM. A bump that removes one fails here, naming it, and the bump PR cannot merge (CI L1)."""

import inspect
import json
import re
from pathlib import Path

import httpx
import litellm
import pytest
from keyconnect_plugin import hooks
from litellm.integrations.custom_logger import CustomLogger
from litellm.llms.anthropic.chat.handler import ModelResponseIterator as AnthropicStreamParser
from litellm.llms.anthropic.messages.adapters.transformation import LiteLLMAnthropicMessagesAdapter
from litellm.llms.base_llm.anthropic_messages.transformation import BaseAnthropicMessagesConfig
from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler
from litellm.llms.vertex_ai.gemini.vertex_and_google_ai_studio_gemini import VertexGeminiConfig
from litellm.proxy.hooks import responses_id_security
from litellm.responses.utils import ResponsesAPIRequestUtils
from litellm.router import CustomRoutingStrategyBase, Router

TOUCHPOINTS = [
    (Router, "set_custom_routing_strategy"),
    (CustomRoutingStrategyBase, "async_get_available_deployment"),
    (BaseAnthropicMessagesConfig, "should_retry_anthropic_messages_on_http_error"),
    (CustomLogger, "log_post_api_call"),
    (AnthropicStreamParser, "chunk_parser"),
    (VertexGeminiConfig, "translate_developer_role_to_system_role"),
    (responses_id_security, "decrypted_response_id"),
    (ResponsesAPIRequestUtils, "decode_previous_response_id_to_original_previous_response_id"),
    (LiteLLMAnthropicMessagesAdapter, "translate_streaming_openai_chunk_to_anthropic_content_block"),
]


def _overridden_hooks() -> list[str]:
    src = Path(inspect.getfile(hooks)).read_text()
    return sorted(set(re.findall(r"async def (async_\w+)\(", src)) - {"async_get_available_deployment"})


def missing() -> list[str]:
    out = [f"{cls.__name__}.{name}" for cls, name in TOUCHPOINTS if not callable(getattr(cls, name, None))]
    out += [f"CustomLogger.{name}" for name in _overridden_hooks() if not callable(getattr(CustomLogger, name, None))]
    return out


def test_the_router_holds_the_installed_strategy():
    router = Router(model_list=[{"model_name": "m", "litellm_params": {"model": "openai/m", "api_key": "k"}}])
    assert router._core._custom_strategy is None
    strategy = CustomRoutingStrategyBase()
    router.set_custom_routing_strategy(strategy)
    assert router._core._custom_strategy is strategy
    router.update_settings(routing_strategy="least-busy")  # drops it: `ensure_installed` runs per request
    assert router._core._custom_strategy is None


def test_every_touchpoint_exists_in_the_installed_litellm():
    assert len(_overridden_hooks()) >= 6
    assert missing() == []


@pytest.mark.parametrize("cls, name", [(Router, "set_custom_routing_strategy"), (CustomLogger, "async_pre_call_hook")])
def test_a_removed_touchpoint_is_named(monkeypatch, cls, name):
    monkeypatch.setattr(cls, name, None)  # removed upstream (may live on a base class)
    assert missing() == [f"{cls.__name__}.{name}"]


def _sse(t: str, **d: object) -> str:
    return f"event: {t}\ndata: {json.dumps({'type': t, **d})}\n\n"


async def test_raw_anthropic_data_reaches_log_post_api_call(monkeypatch):
    # "Output items never omitted": LiteLLM's Anthropic -> chat parser drops a block it has no mapping for
    # (container_upload, mcp_tool_use, ...). The plugin sees the raw data through `log_post_api_call`: the answer
    # body as text, or the stream parser whose `chunk_parser` LiteLLM calls (by instance lookup) per raw event.
    msg = {"id": "m", "type": "message", "role": "assistant", "model": "x", "usage": {"input_tokens": 1}}
    upload = {"type": "container_upload", "file_id": "f"}
    sse = (
        _sse("message_start", message={**msg, "content": []})
        + _sse("content_block_start", index=0, content_block=upload)
        + _sse("content_block_stop", index=0)
        + _sse("message_delta", delta={"stop_reason": "end_turn"}, usage={"output_tokens": 1})
        + _sse("message_stop")
    )

    def upstream(req: httpx.Request) -> httpx.Response:
        if json.loads(req.content).get("stream"):
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200, json={**msg, "content": [{"type": "text", "text": "a"}, upload], "stop_reason": "end_turn"}
        )

    seen: list = []

    class Rec(CustomLogger):
        def log_post_api_call(self, kwargs, response_obj, start_time, end_time):
            raw = kwargs.get("original_response")
            if isinstance(raw, str) and raw.startswith("{"):
                seen.append(json.loads(raw))
            elif callable(parse := getattr(raw, "chunk_parser", None)):
                raw.chunk_parser = lambda chunk, _p=parse: (seen.append(chunk), _p(chunk=chunk))[1]

    monkeypatch.setattr(litellm, "callbacks", [Rec()])
    client = AsyncHTTPHandler()
    client.client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    kw = {"model": "anthropic/x", "messages": [{"role": "user", "content": "hi"}], "api_key": "k", "client": client}
    await litellm.acompletion(**kw)
    assert seen[-1]["content"][1] == upload
    seen.clear()
    async for _ in await litellm.acompletion(**kw, stream=True):
        pass
    assert {"type": "content_block_start", "index": 0, "content_block": upload} in seen
