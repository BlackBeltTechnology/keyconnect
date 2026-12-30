"""Conformance (gateway-runtime "Prompt caching on every provider", "One cache figure for every provider"; change
prompt-caching-all-providers 3.2): per dialect through the stack to the fake provider, the cache fields reach the
upstream and the provider's cached tokens reach the request event (`request_events.cache_read_tokens`).

Claude: the fake under its alias `fake-anthropic` stands in for api.anthropic.com (`KEYCONNECT_TEST_PROMPT_CACHE_HOSTS`
in the test example; other suites reach it as `fake-provider`, which stays an Anthropic-compatible host), so the
request gets Anthropic's top-level breakpoint; the answer's `cache_read_input_tokens` is the figure. OpenAI: the
client's `prompt_cache_key` reaches the upstream unchanged; `cached_tokens` is the figure."""

import httpx
import pytest
from kcstack import LITELLM, wait_until
from test_kpi_stream import rows_of

URL = LITELLM["a"]
HIT = 12000
CACHE = {"type": "ephemeral"}
PATHS = {"messages": "/v1/messages", "responses": "/v1/responses", "chat": "/v1/chat/completions"}


def send(dialect: str, key: str, model: str, **extra) -> httpx.Response:
    if dialect == "messages":
        body = {
            "model": model,
            "max_tokens": 32,
            "system": "Be brief.",
            "messages": [{"role": "user", "content": "hi"}],
        }
    elif dialect == "responses":
        body = {"model": model, "instructions": "Be brief.", "input": "hi"}
    else:
        body = {
            "model": model,
            "messages": [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}],
        }
    r = httpx.post(
        f"{URL}{PATHS[dialect]}", headers={"Authorization": f"Bearer {key}"}, json={**body, **extra}, timeout=60
    )
    assert r.status_code == 200, r.text
    return r


def cached_tokens_of(user: str) -> list[int]:
    assert wait_until(lambda: len(rows_of(user)) == 1, timeout=30)
    return [int(c) for (c,) in rows_of(user, "cache_read_tokens")]


@pytest.mark.parametrize("dialect", ["messages", "responses", "chat"])
def test_claude_breakpoint_reaches_upstream_and_cache_read_reaches_event(kc, fake, dialect):
    ben = kc.user(f"ben-{dialect}", "platform")
    aid = kc.account(
        "C",
        kc.id("ana"),
        "platform",
        family="anthropic",
        provider="anthropic",
        litellm_params={"model": "anthropic/{aid}", "api_base": "http://fake-anthropic:9000", "api_key": "fake"},
    )
    usage = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": HIT, "cache_creation_input_tokens": 7}
    answer = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": aid,
        "content": [{"type": "text", "text": "ok"}],
        "stop_reason": "end_turn",
        "usage": usage,
    }
    fake.set(aid, body=answer)
    send(dialect, kc.key(ben), kc.model)
    (up,) = [r["body"] for r in fake.requests() if r["path"] == "/v1/messages"]
    assert up.get("cache_control") == CACHE
    assert cached_tokens_of(ben) == [HIT]


@pytest.mark.parametrize("dialect", ["responses", "chat"])
def test_openai_cache_key_reaches_upstream_and_cached_tokens_reach_event(kc, fake, dialect):
    ben = kc.user(f"ana-{dialect}", "platform")
    aid = kc.account("A", kc.id("kenji"), "platform")
    if dialect == "responses":
        usage = {
            "input_tokens": HIT + 10,
            "output_tokens": 5,
            "total_tokens": HIT + 15,
            "input_tokens_details": {"cached_tokens": HIT},
            "output_tokens_details": {"reasoning_tokens": 0},
        }
        msg = {
            "type": "message",
            "id": "msg_1",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": "ok", "annotations": []}],
        }
        answer = {
            "id": "resp_1",
            "object": "response",
            "created_at": 1,
            "status": "completed",
            "model": aid,
            "output": [msg],
            "usage": usage,
        }
    else:
        usage = {
            "prompt_tokens": HIT + 10,
            "completion_tokens": 5,
            "total_tokens": HIT + 15,
            "prompt_tokens_details": {"cached_tokens": HIT},
        }
        answer = {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 1,
            "model": aid,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": usage,
        }
    fake.set(aid, body=answer)
    send(dialect, kc.key(ben), kc.model, prompt_cache_key="s-1")
    (up,) = [r["body"] for r in fake.requests() if r["path"] == PATHS[dialect]]
    assert up.get("prompt_cache_key") == "s-1"
    assert "cache_control" not in up
    assert cached_tokens_of(ben) == [HIT]
