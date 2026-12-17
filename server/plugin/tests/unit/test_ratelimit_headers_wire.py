"""Anthropic usage headers on the wire (L1, no stack): LiteLLM's SDK against the in-process fake provider, then the
plugin's `async_post_call_response_headers_hook` with the request data and answer the proxy hands it. LiteLLM keeps
the upstream headers only as `llm_provider-*` (and not at all on a non-streamed /v1/messages answer or the streamed
Responses bridge), so pi never sees `anthropic-ratelimit-unified-*`. gateway-runtime "Anthropic usage headers reach
the client". See change: forward-anthropic-ratelimit-headers"""

import datetime
import uuid

import httpx
import litellm
import pytest
from keyconnect_plugin.hooks import KeyConnectHandler
from litellm.litellm_core_utils.litellm_logging import Logging

MODEL = "claude-haiku-5-5"
UNIFIED = {
    "anthropic-ratelimit-unified-5h-utilization": "0.42",
    "anthropic-ratelimit-unified-7d-utilization": "0.10",
    "anthropic-ratelimit-unified-status": "allowed",
}
OTHER = {"x-upstream-other": "1", "anthropic-ratelimit-tokens-remaining": "5"}


@pytest.fixture
def handler(redis_kc):
    h = KeyConnectHandler()
    h._r = redis_kc
    return h


def control(base, model, headers):
    httpx.post(f"{base}/_reset", json={}).raise_for_status()
    httpx.post(f"{base}/_control", json={"model": model, "headers": headers}).raise_for_status()


async def call(dialect, model, base, stream):
    """One request as the proxy makes it: the proxy's logging object travels in the request data."""
    cid = str(uuid.uuid4())
    lo = Logging(model, [], stream, "x", datetime.datetime.now(), cid, cid)
    kw = {"model": model, "api_base": base, "api_key": "sk-ant-oat01-x", "max_tokens": 32, "litellm_logging_obj": lo}
    if stream:
        kw["stream"] = True
    if dialect == "messages":
        r = await litellm.anthropic.messages.acreate(messages=[{"role": "user", "content": "hi"}], **kw)
    elif dialect == "responses":
        r = await litellm.aresponses(input="hi", **kw)
    else:
        r = await litellm.acompletion(messages=[{"role": "user", "content": "hi"}], **kw)
    return {"litellm_call_id": cid, "litellm_logging_obj": lo}, r


async def headers_for(handler, data, r):
    return await handler.async_post_call_response_headers_hook(data=data, user_api_key_dict=None, response=r)


@pytest.mark.parametrize("dialect", ["messages", "responses", "chat"])
@pytest.mark.parametrize("stream", [False, True])
async def test_unified_headers_reach_the_client(handler, fake_base, dialect, stream):
    control(fake_base, MODEL, {**UNIFIED, **OTHER})
    data, r = await call(dialect, f"anthropic/{MODEL}", fake_base, stream)
    # headers go out before the first chunk: the hook runs before the stream is read
    assert await headers_for(handler, data, r) == UNIFIED
    if stream:
        async for _ in r:
            pass


@pytest.mark.parametrize("dialect", ["responses", "chat"])
async def test_through_the_router_streamed(handler, fake_base, dialect):
    """The proxy calls the Router, which wraps a streamed Responses bridge in `FallbackResponsesStreamWrapper`
    (source kept as `_billing_source`, the hidden params copied before the bridge has any)."""
    control(fake_base, MODEL, UNIFIED)
    model = f"anthropic/{MODEL}"
    router = litellm.Router(
        model_list=[{"model_name": model, "litellm_params": {"model": model, "api_base": fake_base, "api_key": "k"}}]
    )
    cid = str(uuid.uuid4())
    kw = {"model": model, "max_tokens": 32, "stream": True, "litellm_call_id": cid}
    if dialect == "responses":
        r = await router.aresponses(input="hi", **kw)
    else:
        r = await router.acompletion(messages=[{"role": "user", "content": "hi"}], **kw)
    assert await headers_for(handler, {"litellm_call_id": cid}, r) == UNIFIED
    async for _ in r:
        pass


@pytest.mark.parametrize("dialect", ["messages", "responses", "chat"])
@pytest.mark.parametrize("stream", [False, True])
async def test_no_unified_headers_without_them_upstream(handler, fake_base, dialect, stream):
    control(fake_base, MODEL, OTHER)
    data, r = await call(dialect, f"anthropic/{MODEL}", fake_base, stream)
    assert not await headers_for(handler, data, r)


@pytest.mark.parametrize("dialect", ["responses", "chat"])
@pytest.mark.parametrize("stream", [False, True])
async def test_openai_account_gets_none(handler, fake_base, dialect, stream):
    control(fake_base, "gpt-5-mini", OTHER)
    data, r = await call(dialect, "openai/gpt-5-mini", f"{fake_base}/v1", stream)
    assert not await headers_for(handler, data, r)


async def test_messages_answer_from_another_provider_drops_stale_anthropic_headers(handler):
    """A failed Anthropic attempt left its headers on the shared logging object; another provider served."""
    lo = Logging("m", [], False, "x", datetime.datetime.now(), "c", "c")
    lo.model_call_details.update(response_headers=UNIFIED, custom_llm_provider="openai")
    got = await headers_for(handler, {"litellm_logging_obj": lo}, {"type": "message", "content": []})
    assert not got
