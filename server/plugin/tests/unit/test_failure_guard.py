"""L1: failure origin/class (spike 2.9 rule), cooldown anomaly log (3.25), output guard detection (spike 2.14)."""

import logging
import time

import httpx
import litellm
import pytest
from keyconnect_plugin import failure, guard
from keyconnect_plugin.events import Origin, StatusClass
from litellm.integrations.custom_logger import CustomLogger

NOW = 1_700_000_000_000
DAY = 86_400_000


def provider(exc, headers=None, dep="dep-A"):
    exc.failed_deployment_id = dep
    exc.litellm_response_headers = headers or {}
    return exc


def rate_limit(**kw):
    return litellm.RateLimitError(message="slow down", llm_provider="anthropic", model="m", **kw)


def test_gateway_refusal():
    e = failure.refusal(429, "keyconnect_no_room", "no room", 1200)
    f = failure.classify(e, NOW)
    assert (f.origin, f.status_class, f.http_status, f.cooldown) == (
        Origin.GATEWAY,
        StatusClass.KEYCONNECT_NO_ROOM,
        429,
        None,
    )
    assert e.headers == {"x-keyconnect-origin": "gateway", "retry-after": "1200"}
    assert failure.classify(failure.refusal(404, "keyconnect_model_not_available", "x")).status_class is (
        StatusClass.GATEWAY_REFUSAL
    )


def test_litellm_key_limit_is_not_provider():
    # spike 2.9: ProxyRateLimitError-like 429 without failed_deployment_id -> litellm, no cooldown
    f = failure.classify(rate_limit(), NOW)
    assert (f.origin, f.status_class, f.cooldown) == (Origin.LITELLM, StatusClass.KEY_LIMIT, None)


def test_provider_429_with_and_without_reset():
    f = failure.classify(provider(rate_limit(), {"retry-after": "3000"}), NOW)
    assert (f.origin, f.status_class, f.cooldown, f.reset_ms) == (
        Origin.PROVIDER,
        StatusClass.PROVIDER_QUOTA,
        "429",
        NOW + 3_000_000,
    )
    assert failure.classify(provider(rate_limit()), NOW).reset_ms == 0
    unified = {"anthropic-ratelimit-unified-reset": str((NOW + 50 * 60_000) // 1000)}
    assert failure.classify(provider(rate_limit(), unified), NOW).reset_ms == NOW + 50 * 60_000


ANTHROPIC_429 = '{"type":"error","error":{"type":"rate_limit_error","message":"Error"}}'
UNIFIED = "anthropic_unified"  # the account's quota header kind: a Claude subscription


def claude_429(headers=None, body=ANTHROPIC_429):
    return provider(
        litellm.RateLimitError(message=f"AnthropicException - {body}", llm_provider="anthropic", model="m"), headers
    )


@pytest.mark.parametrize(
    "headers",
    [
        {},  # live staging: claude-haiku-5-5 on a Claude Max token, no unified headers
        {"retry-after": "20"},
        {"anthropic-ratelimit-unified-status": "allowed", "anthropic-ratelimit-unified-5h-utilization": "0.11"},
        {"anthropic-ratelimit-unified-status": "allowed_warning", "anthropic-ratelimit-unified-7d-utilization": "0.89"},
    ],
)
def test_claude_subscription_429_without_exhausted_window_is_a_model_refusal(headers):
    f = failure.classify(claude_429(headers), NOW, quota_kind=UNIFIED)
    assert (f.origin, f.http_status, f.cooldown) == (Origin.PROVIDER, 429, "model")
    assert (f.provider_type, f.provider_message) == ("rate_limit_error", "Error")
    assert f.reset_ms == (NOW + 20_000 if "retry-after" in headers else 0)
    assert failure.retryable(f)  # another account may serve the model


@pytest.mark.parametrize(
    "headers",
    [
        {"anthropic-ratelimit-unified-status": "rejected"},
        {"anthropic-ratelimit-unified-5h-status": "rejected"},
        {"anthropic-ratelimit-unified-status": "allowed", "anthropic-ratelimit-unified-5h-utilization": "1.0"},
        {"anthropic-ratelimit-unified-7d-utilization": "1.02"},
    ],
)
def test_claude_subscription_window_exhaustion_cools_the_account(headers):
    reset = {"anthropic-ratelimit-unified-reset": str((NOW + 50 * 60_000) // 1000)}
    f = failure.classify(claude_429({**headers, **reset}), NOW, quota_kind=UNIFIED)
    assert (f.cooldown, f.reset_ms) == ("429", NOW + 50 * 60_000)


def test_other_providers_429_still_cool_the_account():
    assert failure.classify(claude_429(), NOW).cooldown == "429"  # no quota kind: API key, OpenAI, ...
    assert failure.classify(claude_429(), NOW, quota_kind="codex").cooldown == "429"


def test_provider_error_text_kept_secrets_scrubbed():
    body = (
        '{"type":"error","error":{"type":"rate_limit_error","message":"key sk-ant-oat01-AbCdEfGhIjKlMnOp is limited"}}'
    )
    f = failure.classify(claude_429(body=body), NOW, quota_kind=UNIFIED)
    assert f.provider_message == "key [redacted] is limited"
    plain = provider(
        litellm.RateLimitError(message="AnthropicException - too many", llm_provider="anthropic", model="m")
    )
    f = failure.classify(plain, NOW, quota_kind=UNIFIED)
    assert (f.provider_type, f.provider_message) == ("rate_limit_error", "too many")


def test_provider_5xx_overload_401_403():
    e5 = provider(litellm.InternalServerError(message="boom", llm_provider="openai", model="m"))
    assert failure.classify(e5, NOW).cooldown == "5xx"
    over = provider(
        litellm.InternalServerError(
            message='{"type":"overloaded_error"} Overloaded', llm_provider="anthropic", model="m"
        )
    )
    f = failure.classify(over, NOW)
    assert f.status_class is StatusClass.OVERLOADED and f.cooldown is None
    auth = provider(litellm.AuthenticationError(message="expired", llm_provider="anthropic", model="m"))
    assert failure.classify(auth, NOW).refresh
    denied = provider(
        litellm.PermissionDeniedError(
            message="region",
            llm_provider="anthropic",
            model="m",
            response=httpx.Response(403, request=httpx.Request("POST", "http://x")),
        )
    )
    f = failure.classify(denied, NOW)
    assert not f.refresh and f.cooldown is None and f.http_status == 403
    timeout = provider(litellm.Timeout(message="t", model="m", llm_provider="openai"))
    assert failure.classify(timeout, NOW).cooldown == "timeout"
    # a real provider timeout has no response, so no response headers (3.60 E1001: still a provider timeout)
    bare = litellm.Timeout(message="t", model="m", llm_provider="openai")
    f = failure.classify(bare, NOW, deployment_id="dep-A")
    assert (f.origin, f.cooldown) == (failure.Origin.PROVIDER, "timeout")
    assert failure.classify(litellm.Timeout(message="t", model="m", llm_provider="openai"), NOW).origin is (
        failure.Origin.LITELLM
    )


@pytest.mark.parametrize(("extra_ms", "anomaly"), [(0, False), (1000, True)])
def test_cooldown_anomaly_log(caplog, extra_ms, anomaly):
    # 3.25 (E127)
    with caplog.at_level(logging.WARNING, logger="keyconnect.failure"):
        failure.check_reset("A", NOW + 31 * DAY + extra_ms, NOW)
    assert ("anomaly" in caplog.text) is anomaly


# ------------------------------------------------------------------ output guard
@pytest.mark.parametrize(
    ("resp", "empty"),
    [
        ({"object": "response", "output": []}, True),
        ({"output": [{"type": "message", "content": [{"type": "output_text", "text": ""}]}]}, True),
        ({"output": [{"type": "function_call", "name": "f"}]}, False),
        ({"choices": [{"message": {"content": None}}]}, True),
        ({"choices": [{"message": {"content": "hi"}}]}, False),
        ({"choices": [{"message": {"content": None, "tool_calls": [{"id": "1"}]}}]}, False),
        ({"type": "message", "content": []}, True),
        ({"type": "message", "content": [{"type": "text", "text": "x"}]}, False),
    ],
)
def test_is_empty(resp, empty):
    assert guard.is_empty(resp) is empty


def test_stream_watch_messages_raw():
    w = guard.StreamWatch()
    assert not w.observe(b"event: message_start\ndata: {}\n\n")
    assert w.observe(b"event: message_delta\ndata: {}\n\nevent: message_stop\ndata: {}\n\n")
    w = guard.StreamWatch()
    w.observe(b"event: content_block_start\ndata: {}\n\n")
    assert not w.observe(b"event: message_stop\ndata: {}\n\n") and w.terminal


def test_stream_watch_chat_chunks():
    w = guard.StreamWatch()
    assert w.observe({"choices": [{"delta": {}, "finish_reason": "stop"}]})
    w = guard.StreamWatch()
    w.observe({"choices": [{"delta": {"content": "x"}}]})
    assert not w.observe({"choices": [{"delta": {}, "finish_reason": "stop"}]})


def test_stream_watch_responses_events():
    class Ev:
        def __init__(self, t, item=None):
            self.type, self.item = t, item

    w = guard.StreamWatch()
    w.observe(Ev("response.created"))
    w.observe(Ev("response.output_item.done", {"type": "message", "content": []}))
    assert w.observe(Ev("response.completed"))
    w = guard.StreamWatch()
    w.observe(Ev("response.output_text.delta"))
    assert not w.observe(Ev("response.completed"))


def test_unrepresentable_items_through_the_responses_bridge():
    # protocol-conformance "Output items never omitted" (4.19): a Responses item the chat bridge has no form for
    from keyconnect_plugin.events import Dialect

    class Ev:
        def __init__(self, t, item=None):
            self.type, self.item = t, item

    image = {"type": "image_generation_call", "id": "ig_1"}
    assert guard.unrepresentable(Ev("response.output_item.added", image), Dialect.MESSAGES) == "image_generation_call"
    assert guard.unrepresentable({"type": "response.output_item.done", "item": image}, Dialect.CHAT)
    assert guard.unrepresentable(Ev("response.output_item.added", image), Dialect.RESPONSES) is None  # native
    for t in ("message", "function_call", "custom_tool_call", "reasoning"):
        assert guard.unrepresentable(Ev("response.output_item.added", {"type": t}), Dialect.MESSAGES) is None
    assert guard.unrepresentable(Ev("response.output_item.added", {"type": "tool_search_call"}), Dialect.CHAT) is None
    assert guard.unrepresentable(Ev("response.output_text.delta"), Dialect.MESSAGES) is None
    # a whole (non-streamed) Responses answer
    whole = {"id": "resp_1", "object": "response", "output": [{"type": "message", "content": []}, image]}
    assert guard.unrepresentable(whole, Dialect.MESSAGES) == "image_generation_call"
    assert guard.unrepresentable({"choices": []}, Dialect.MESSAGES) is None  # chat answers carry no items
    e = guard.unrepresentable_refusal("image_generation_call", Dialect.MESSAGES)
    assert (e.type, e.code) == (guard.UNREPRESENTABLE, "502") and "image_generation_call" in e.message


def test_unmapped_blocks_in_raw_anthropic_and_gemini_data():
    # "Output items never omitted" for a Responses / Chat client served by Anthropic or Gemini: LiteLLM's provider
    # parser drops a block with no chat mapping, so the plugin checks the raw provider data
    from keyconnect_plugin.events import Dialect

    def start(t):
        return {"type": "content_block_start", "index": 0, "content_block": {"type": t}}

    for t in guard.ANTHROPIC_MAPPED:
        assert guard.unmapped_upstream(start(t)) is None
    assert guard.unmapped_upstream(start("container_upload")) == "container_upload"
    assert guard.unmapped_upstream(start("web_fetch_tool_result")) == "web_fetch_tool_result"  # hidden fields only
    assert guard.unmapped_upstream({"type": "content_block_delta", "delta": {"type": "text_delta"}}) is None
    answer = {"type": "message", "content": [{"type": "text", "text": "a"}, {"type": "mcp_tool_use", "id": "m"}]}
    assert guard.unmapped_upstream(answer) == "mcp_tool_use"
    parts = [{"text": "t", "thought": True, "thoughtSignature": "s"}, {"functionCall": {}}, {"inlineData": {}}]
    assert guard.unmapped_upstream({"candidates": [{"content": {"parts": parts}}]}) is None
    code = {"candidates": [{"content": {"parts": [{"text": "a"}, {"executableCode": {"code": "1"}}]}}]}
    assert guard.unmapped_upstream(code) == "executableCode"
    assert guard.unmapped_upstream({"object": "response", "output": []}) is None  # a Responses upstream
    assert guard.unmapped_upstream("text") is None
    e = guard.unrepresentable_refusal("container_upload", Dialect.RESPONSES, from_responses=False)
    assert "Responses API;" in e.message and "Use the" not in e.message
    assert "Use the" not in guard.unrepresentable_refusal("x", Dialect.CHAT, from_responses=False).message


ZAI = "0123456789abcdef0123456789abcdef.AbCdEfGh12345678"


@pytest.mark.parametrize(
    "secret",
    [
        "gsk_" + "a1" * 20,
        "xai-" + "b2" * 20,
        ZAI,
        "org-AbC123dEf456",
        "ana.kiss@example.com",
        "own-odd-key-format-1234",
    ],
)
def test_a_provider_error_names_no_credential_and_no_owner(secret):
    e = litellm.InternalServerError(message=f"Incorrect key {secret} provided", llm_provider="groq", model="m")
    e.body = {"error": {"message": f"bad {secret}", "param": [secret]}}
    failure.scrub(e, "own-odd-key-format-1234")
    assert secret not in str(e) + repr(e.args) + repr(e.body) + e.message
    assert "Incorrect key [redacted] provided" in e.message


def test_an_ordinary_provider_error_is_left_as_it_is():
    text = "Rate limit reached for gpt-5 in user messages: 3 of 3 per min. Visit https://platform.openai.com/account"
    e = litellm.RateLimitError(message=text, llm_provider="openai", model="m")
    before = (e.message, str(e), e.args)
    failure.scrub(e)
    assert (e.message, str(e), e.args) == before


def test_field_names_and_plain_words_survive():
    text = (
        "tools.0.web_search_20250305.user_location: Field required (user_provided, org-level-rate-limit, proj_settings)"
    )
    e = litellm.BadRequestError(message=text, llm_provider="anthropic", model="m")
    failure.scrub(e)
    assert text in e.message


def test_a_long_unbroken_text_is_cleaned_quickly():
    e = litellm.InternalServerError(message="a.b-" * 50_000 + " ana@example.com", llm_provider="x", model="m")
    t0 = time.perf_counter()
    failure.scrub(e)
    assert time.perf_counter() - t0 < 0.5 and "ana@" not in e.message


def test_headers_that_name_the_owner_are_dropped():
    e = litellm.RateLimitError(message="x", llm_provider="openai", model="m")
    e.litellm_response_headers = httpx.Headers(
        {
            "openai-organization": "acme-corp",
            "openai-project": "p",
            "anthropic-organization-id": "o",
            "retry-after": "7",
        }
    )
    failure.scrub(e)
    assert dict(e.litellm_response_headers) == {"retry-after": "7"}


def test_the_headers_of_the_providers_response_are_cleaned():
    """LiteLLM relays the headers of `response` before its own copy."""
    r = httpx.Response(429, headers={"openai-organization": "acme", "x-ratelimit-limit-requests": "3"})
    e = litellm.RateLimitError(message="x", llm_provider="openai", model="m", response=r)
    failure.scrub(e)
    assert dict(e.response.headers) == {"x-ratelimit-limit-requests": "3"}
    assert failure.classify(e, 0, "dep").http_status == 429


def test_the_retry_loop_sees_no_retry_after_the_cooldown_does():
    shared = {"retry-after": "20", "x": "1"}
    r = httpx.Response(429, headers=shared)
    original = litellm.RateLimitError(message="x", llm_provider="openai", model="m", response=r)
    original.litellm_response_headers = shared
    copy = litellm.RateLimitError.__new__(litellm.RateLimitError)  # as LiteLLM hands it to the hook
    copy.__dict__.update(original.__dict__)
    failure.scrub(copy)
    failure.take_retry_after(copy, shared)
    assert "retry-after" not in original.response.headers and original.litellm_response_headers == {"x": "1"}
    assert failure.classify(copy, 1_000, "dep").reset_ms == 21_000


def test_an_answered_provider_text_never_reaches_a_log(caplog):
    from keyconnect_plugin import logscrub

    logscrub.install()
    e = litellm.InternalServerError(
        message="OpenAIException - echo: my secret prompt text", llm_provider="x", model="m"
    )
    e.litellm_response_headers = {}
    out = failure.answer(e, failure.classify(e, 0, "dep"), openai=True)
    assert "my secret prompt text" in out.message
    try:
        raise out
    except Exception as raised:
        logging.getLogger("LiteLLM Proxy").error("Exception occured - %s", raised.message, exc_info=True)
    assert "my secret prompt text" not in caplog.text and logscrub.REDACTED in caplog.text


@pytest.mark.parametrize("model", ["anthropic/x", "openai/x", "groq/x"])
@pytest.mark.parametrize("dialect", ["chat", "responses", "messages"])
async def test_an_unreachable_provider_closes_the_account_and_hides_its_address(model, dialect, monkeypatch):
    seen = []

    class Seen(CustomLogger):
        async def async_post_call_failure_deployment_hook(self, request_data, exception, call_type, **kw):
            seen.append(exception)

    monkeypatch.setattr(litellm, "callbacks", [Seen()])
    params = {"model": model, "api_base": "http://127.0.0.1:9", "api_key": "k"}
    router = litellm.Router([{"model_name": "m", "litellm_params": params, "model_info": {"id": "d"}}], num_retries=0)
    turn = [{"role": "user", "content": "x"}]
    with pytest.raises(Exception):  # noqa: B017
        if dialect == "chat":
            await router.acompletion(model="m", messages=turn)
        elif dialect == "responses":
            await router.aresponses(model="m", input="x")
        else:
            await router.aanthropic_messages(model="m", max_tokens=5, messages=turn)
    f = failure.classify(seen[-1], 0, "d")
    assert (f.origin, f.cooldown) == (Origin.PROVIDER, "5xx")
    failure.scrub(seen[-1])
    assert "127.0.0.1" not in failure.answer(seen[-1], f, openai=True).message


def test_an_error_litellm_makes_itself_closes_no_account():
    e = litellm.APIConnectionError(message="'NoneType' object is not a mapping", llm_provider="x", model="m")
    assert failure.classify(e, 0, "d").origin is Origin.LITELLM
