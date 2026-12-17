"""Conformance: Anthropic usage headers reach the client through the edge (gateway-runtime "Anthropic usage headers
reach the client"). pi shows Claude's 5-hour and weekly usage from `anthropic-ratelimit-unified-*`; LiteLLM alone
sends them only as `llm_provider-*` (and not at all on the streamed Responses bridge or a non-streamed Messages
answer). Every dialect, streamed and not; an OpenAI account adds none. See change: forward-anthropic-ratelimit-headers
"""

import httpx
import pytest
from kcstack import PROXY
from test_claude_code_compat import HAIKU4, claude_max

UNIFIED = {
    "anthropic-ratelimit-unified-5h-utilization": "0.42",
    "anthropic-ratelimit-unified-7d-utilization": "0.10",
    "anthropic-ratelimit-unified-status": "allowed",
}
PATHS = {"messages": "/v1/messages", "responses": "/v1/responses", "chat": "/v1/chat/completions"}


def body(dialect: str, model: str, stream: bool) -> dict:
    b: dict = {"model": model, "max_tokens": 64, "stream": stream}
    if dialect == "responses":
        return {"model": model, "input": "hi", "stream": stream}
    return {**b, "messages": [{"role": "user", "content": "hi"}]}


def ask(key: str, dialect: str, model: str, stream: bool) -> httpx.Headers:
    headers = {"Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01"}
    with httpx.stream(
        "POST", f"{PROXY}{PATHS[dialect]}", headers=headers, json=body(dialect, model, stream), timeout=60
    ) as r:
        r.read()
        assert r.status_code == 200, r.text
        return r.headers


def unified(h: httpx.Headers) -> dict:
    return {k: v for k, v in h.items() if k.lower().startswith("anthropic-ratelimit-unified-")}


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("dialect", list(PATHS))
def test_claude_usage_headers_reach_the_client(kc, fake, dialect, stream):
    ben = kc.user("ben", "platform")
    claude_max(kc)
    fake.set(HAIKU4, headers=UNIFIED)
    assert unified(ask(kc.key(ben), dialect, f"anthropic/{HAIKU4}", stream)) == UNIFIED


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("dialect", ["responses", "chat"])
def test_openai_account_adds_none(kc, fake, dialect, stream):
    ben = kc.user("ben", "platform")
    aid = kc.account("O", kc.id("ana"), "platform")
    fake.set(aid, headers={"x-ratelimit-remaining-requests": "5"})
    assert unified(ask(kc.key(ben), dialect, kc.model, stream)) == {}
