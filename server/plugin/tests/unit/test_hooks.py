"""L1: the LiteLLM callback end to end against an in-memory redis-kc and a stub router."""

import asyncio
import json
import time
from types import SimpleNamespace

import litellm
import pytest
from keyconnect_plugin import failure, hooks
from keyconnect_plugin.events import REQUEST_STREAM, SIGNAL_STREAM, Origin, RequestEvent, Signal
from keyconnect_plugin.ledger import keys

CLAUDE = "anthropic/claude-sonnet-4-5"


class StubCore:
    _custom_strategy = None  # LiteLLM: the strategy that picks every deployment, or None


class StubRouter:
    def __init__(self, deployments, fail_install=False):
        self._core = StubCore()
        self.deployments_ = deployments
        self.fail_install = fail_install
        self.installs = 0

    def registry(self):
        return SimpleNamespace(
            deployments=lambda model: self.deployments_, names=lambda: [d["model_name"] for d in self.deployments_]
        )

    def set_custom_routing_strategy(self, strategy):
        if self.fail_install:
            raise RuntimeError("touchpoint moved")
        self.installs += 1
        self._core._custom_strategy = strategy


def dep(dep_id, model="anthropic/*"):
    return {"model_name": model, "litellm_params": {"model": model}, "model_info": {"id": dep_id}}


@pytest.fixture
async def gw(redis_kc, seed, monkeypatch):
    router = StubRouter([dep("dep-A"), dep("dep-R")])
    monkeypatch.setattr(hooks, "_router", lambda: router)
    h = hooks.KeyConnectHandler()
    h._r = redis_kc
    monkeypatch.setattr(h, "_start_copy", lambda: None)

    async def now_ms():
        return seed.NOW

    monkeypatch.setattr(h, "now_ms", now_ms)
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "A", "ben", "platform", [CLAUDE])
    await seed.account(redis_kc, "R", "cara", "research", [CLAUDE])
    return SimpleNamespace(h=h, r=redis_kc, router=router, seed_now=seed.NOW)


def key(user="priya"):
    return SimpleNamespace(metadata={"kc_user": user} if user else {}, api_key="hashed-key")


def request(cid="req-1", stream=False, path="/v1/responses"):
    return {
        "model": CLAUDE,
        "litellm_call_id": cid,
        "stream": stream,
        "input": [{"role": "user", "content": "hi"}],
        "proxy_server_request": {"url": f"http://litellm:4000{path}", "headers": {}},
    }


async def call(gw, cid="req-1", **kw):
    data = request(cid, **kw)
    await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    return data, await gw.router._core._custom_strategy.async_get_available_deployment(
        CLAUDE, request_kwargs={"litellm_call_id": cid}
    )


async def events(r, stream=REQUEST_STREAM):
    return [
        RequestEvent.from_fields(f) if stream == REQUEST_STREAM else Signal.from_fields(f)
        for _, f in await r.xrange(stream)
    ]


async def test_routes_only_to_the_callers_group_and_reserves(gw):
    _, chosen = await call(gw)
    assert chosen["model_info"]["id"] == "dep-A"
    assert gw.router.installs == 1
    held = await gw.r.hgetall(keys.account_reservations(account_id="A"))
    assert list(held) == ["req-1"] and held["req-1"].startswith("priya|spare|0.5|")
    assert await gw.r.zscore(keys.active(account_id="A"), "priya") is not None
    assert await gw.r.hlen(keys.account_reservations(account_id="R")) == 0


async def test_success_settles_and_writes_one_event(gw):
    data, _ = await call(gw)
    resp = {
        "id": "resp_1",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "hi"}]}],
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }
    kwargs = {"litellm_call_id": "req-1", "response_cost": 0.42}
    assert await gw.h.async_post_call_success_hook(data, key(), resp) is resp
    await gw.h.async_log_success_event(kwargs, resp, None, None)
    await gw.h.async_log_success_event(kwargs, resp, None, None)  # once per request
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0
    assert await gw.r.zrange(keys.spend(account_id="A"), 0, -1) == ["req-1|0.42"]
    (ev,) = await events(gw.r)
    assert (ev.user_id, ev.group_id, ev.account_id, ev.status_class, ev.input_tokens, ev.cost_list_usd) == (
        "priya",
        "platform",
        "A",
        "success",
        10,
        0.42,
    )
    assert 0 < ev.route_ms < 1000  # strategy + reservation time in the plugin (3.77 / 7.56 latency budget)
    assert await gw.r.get(keys.pin_response(response_id="resp_1"))  # follow-ups by previous_response_id


async def test_success_observes_quota_headers(gw, seed):
    # 7.1 passive quota: rate-limit headers of a successful answer -> window snapshot + `window` signal
    await gw.r.hset(keys.account(account_id="A"), "quota_headers", "anthropic_unified")
    await call(gw)
    reset_s = seed.NOW // 1000 + 3600
    resp = litellm.ModelResponse(choices=[{"message": {"role": "assistant", "content": "hi"}}])
    resp._hidden_params["additional_headers"] = {
        "llm_provider-anthropic-ratelimit-unified-5h-utilization": "0.42",
        "llm_provider-anthropic-ratelimit-unified-5h-reset": str(reset_s),
        "x-litellm-call-id": "req-1",
    }
    await gw.h.async_log_success_event({"litellm_call_id": "req-1", "response_cost": 0.1}, resp, None, None)
    w = await gw.r.hgetall(keys.window(account_id="A", window="5h"))
    assert (float(w["used_pct"]), int(w["reset_ms"]), w["source"], w["observed_ms"]) == (
        42.0,
        reset_s * 1000,
        "header",
        str(seed.NOW),
    )
    (sig,) = [s for s in await events(gw.r, SIGNAL_STREAM) if s.kind == "window"]
    assert (sig.account_id, sig.window, sig.used_pct, sig.reset_ms, sig.length_s) == (
        "A",
        "5h",
        42.0,
        reset_s * 1000,
        18000,
    )


async def test_success_without_quota_headers_kind_writes_no_window(gw):
    await call(gw)
    before = await gw.r.hgetall(keys.window(account_id="A", window="5h"))
    resp = litellm.ModelResponse(choices=[{"message": {"role": "assistant", "content": "hi"}}])
    resp._hidden_params["additional_headers"] = {"llm_provider-anthropic-ratelimit-unified-5h-utilization": "0.9"}
    await gw.h.async_log_success_event({"litellm_call_id": "req-1"}, resp, None, None)
    assert await gw.r.hgetall(keys.window(account_id="A", window="5h")) == before
    assert [s for s in await events(gw.r, SIGNAL_STREAM) if s.kind == "window"] == []


async def test_empty_output_non_streamed_is_502(gw):
    # spike 2.14: 200 with no output -> 502 keyconnect_empty_output; reservation released, not settled
    data, _ = await call(gw)
    empty = {"id": "resp_2", "output": []}
    with pytest.raises(Exception) as ei:
        await gw.h.async_post_call_success_hook(data, key(), empty)
    assert ei.value.type == "keyconnect_empty_output" and ei.value.code == "502"
    assert ei.value.headers["x-keyconnect-origin"] == "gateway"
    await gw.h.async_post_call_failure_hook(data, ei.value, key())  # skipped: success logging records it
    await gw.h.async_log_success_event({"litellm_call_id": "req-1", "response_cost": 0.1}, empty, None, None)
    (ev,) = await events(gw.r)
    assert (ev.status_class, ev.http_status, ev.error_type) == ("gateway_refusal", 502, "keyconnect_empty_output")
    assert await gw.r.zcard(keys.spend(account_id="A")) == 0
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0
    (sig,) = await events(gw.r, SIGNAL_STREAM)
    assert sig.kind == "empty_output"


async def test_empty_stream_raises_at_the_terminal_chunk(gw):
    data, _ = await call(gw, stream=True, path="/v1/chat/completions")

    async def upstream():
        yield {"choices": [{"delta": {"role": "assistant"}}]}
        yield {"choices": [{"delta": {}, "finish_reason": "stop"}]}

    got = []
    with pytest.raises(Exception) as ei:
        async for chunk in gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data):
            got.append(chunk)
    assert len(got) == 1 and ei.value.type == "keyconnect_empty_output"


async def test_client_disconnect_releases(gw):
    data, _ = await call(gw, stream=True)

    async def upstream():
        yield {"choices": [{"delta": {"content": "a"}}]}
        yield {"choices": [{"delta": {"content": "b"}}]}

    it = gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data)
    await it.__anext__()
    await it.aclose()
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0
    (ev,) = await events(gw.r)
    assert ev.http_status == 499


async def test_client_disconnect_releases_inside_a_cancelled_scope(gw):
    # 7.63 (X214): Starlette cancels the response task group on disconnect (anyio: every await in the cancelled
    # scope raises again), so the release must not depend on awaiting inside the cancelled task
    import anyio

    data, _ = await call(gw, stream=True)

    async def upstream():
        yield {"choices": [{"delta": {"content": "a"}}]}
        await asyncio.sleep(30)
        yield {"choices": [{"delta": {"content": "b"}}]}

    async def consume():
        async for _ in gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data):
            pass

    async with anyio.create_task_group() as tg:
        tg.start_soon(consume)
        await asyncio.sleep(0.05)
        tg.cancel_scope.cancel()
    for _ in range(50):
        if await gw.r.hlen(keys.account_reservations(account_id="A")) == 0:
            break
        await asyncio.sleep(0.02)
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0
    (ev,) = await events(gw.r)
    assert ev.http_status == 499


async def test_stream_without_a_first_chunk_is_aborted_at_the_total_limit(gw, monkeypatch):
    # 7.26 (E254, adapted to G2): LiteLLM's router reads the first chunk itself, before any plugin hook; a provider
    # sending only keepalives never delivers one. At the total limit: cooldown, release, 408 event, request cancelled
    monkeypatch.setattr(hooks, "STREAM_TOTAL_S", 0.3)

    async def request():
        await call(gw, stream=True)
        await asyncio.sleep(5)  # the router still waiting for the first chunk

    with pytest.raises(asyncio.CancelledError):
        await asyncio.create_task(request())
    assert (await gw.r.hgetall(keys.cooldown(account_id="A")))["reason"] == "timeout"
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0
    (ev,) = await events(gw.r)
    assert (ev.http_status, ev.error_type) == (408, "timeout")


async def test_stream_with_a_first_chunk_is_left_to_the_iterator(gw, monkeypatch):
    monkeypatch.setattr(hooks, "STREAM_TOTAL_S", 0.2)
    await call(gw, stream=True)
    gw.h.ctx["req-1"].first_byte = time.time()
    await asyncio.sleep(0.4)
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 1
    assert not await gw.r.exists(keys.cooldown(account_id="A"))


async def test_stream_finished_at_the_total_limit_completes(gw, monkeypatch):
    # 3.61 (E1002) 599 s: the terminal chunk arrived inside the limit; waiting for the end of the iterator past it
    # is not a provider timeout
    monkeypatch.setattr(hooks, "STREAM_TOTAL_S", 0.2)
    data, _ = await call(gw, stream=True)

    async def upstream():
        yield {"choices": [{"delta": {"content": "a"}, "finish_reason": "stop"}]}
        await asyncio.sleep(0.4)

    got = [c async for c in gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data)]
    assert len(got) == 1 and not await gw.r.exists(keys.cooldown(account_id="A"))


async def test_stream_past_the_total_limit_is_a_timeout_with_backoff(gw, monkeypatch):
    """Cooldown rules (E1002): a stream still running at the total limit is aborted as a provider timeout, the
    client gets a stream error, the account backs off 30 s, the reservation is released."""
    monkeypatch.setattr(hooks, "STREAM_TOTAL_S", 0.3)
    data, _ = await call(gw, stream=True)

    async def upstream():
        while True:
            yield {"choices": [{"delta": {"content": "a"}}]}
            await asyncio.sleep(0.05)

    got = []
    with pytest.raises(Exception) as ei:
        async for chunk in gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data):
            got.append(chunk)
    assert got and "Timeout" in type(ei.value).__name__
    h = await gw.r.hgetall(keys.cooldown(account_id="A"))
    assert h["reason"] == "timeout" and h["streak_5xx"] == "1"
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0
    (ev,) = await events(gw.r)
    assert ev.http_status == 408


async def test_stream_inside_the_total_limit_completes(gw, monkeypatch):
    monkeypatch.setattr(hooks, "STREAM_TOTAL_S", 5)
    data, _ = await call(gw, stream=True)

    async def upstream():
        for _ in range(3):
            await asyncio.sleep(0.05)
            yield {"choices": [{"delta": {"content": "a"}}]}

    got = [c async for c in gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data)]
    assert len(got) == 3 and not await gw.r.exists(keys.cooldown(account_id="A"))


async def test_no_room_refusal_and_failure_event(gw):
    await gw.r.hset(keys.window(account_id="A", window="5h"), "used_pct", "99.9")
    data = request()
    await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    with pytest.raises(Exception) as ei:
        await gw.h.route(CLAUDE, {"litellm_call_id": "req-1"})
    assert ei.value.type == "keyconnect_no_room" and ei.value.headers["retry-after"]
    await gw.h.async_post_call_failure_hook(data, ei.value, key())
    (ev,) = await events(gw.r)
    assert (ev.status_class, ev.origin, ev.account_id) == ("keyconnect_no_room", "gateway", None)
    assert await gw.r.exists(keys.cooldown(account_id="A")) == 0  # a refusal never cools an account down


async def test_refusal_is_final_and_keeps_the_pin(gw, seed):
    # 3.70 (E139): LiteLLM retries a 429 refusal; the re-invoked strategy repeats it, the pin (family) stays
    await seed.account(gw.r, "K", "ana", "platform", [CLAUDE], family="copilot", windows=(("5h", 0.0),))
    gw.router.deployments_.append(dep("dep-K"))
    data = request()
    await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    conv = gw.h.ctx["req-1"].conv
    await gw.h.ledger.pin("hashed-key", conv, "A", CLAUDE, seed.NOW)
    await gw.r.hset(keys.cooldown(account_id="A"), "until_ms", str(seed.NOW + 900_000))
    with pytest.raises(Exception) as first:
        await gw.h.route(CLAUDE, {"litellm_call_id": "req-1"})
    assert first.value.type == "keyconnect_no_room"
    with pytest.raises(Exception) as again:
        await gw.h.route(CLAUDE, {"litellm_call_id": "req-1", "metadata": {"previous_models": [{}]}})
    assert again.value is first.value
    assert await gw.r.hget(keys.pin(key_hash="hashed-key", conv_hash=conv), "account_id") == "A"


async def test_key_without_owner_or_group_refused(gw, seed):
    with pytest.raises(Exception) as ei:
        await gw.h.async_pre_call_hook(key(user=None), None, request(), "aresponses")
    assert ei.value.type == "keyconnect_forbidden"
    await seed.user(gw.r, "ben", "", state="many")
    data = request("req-9")
    await gw.h.async_pre_call_hook(key("ben"), None, data, "aresponses")
    with pytest.raises(Exception) as ei:
        await gw.h.route(CLAUDE, {"litellm_call_id": "req-9"})
    assert ei.value.type == "keyconnect_group_required"


async def _fails(gw, e, dep_id="dep-A", cid="req-1"):
    e.litellm_response_headers = getattr(e, "litellm_response_headers", None) or {}
    await gw.h.async_post_call_failure_deployment_hook(
        {"metadata": {"model_info": {"id": dep_id}}, "litellm_call_id": cid}, e, "x"
    )


async def _answered(gw, e, cid="req-1"):
    """Headers of the error answer: LiteLLM runs the failure hook, then the headers hook, on the same data."""
    data = {"litellm_call_id": cid}
    await gw.h.async_post_call_failure_hook(data, e, None)
    return await gw.h.async_post_call_response_headers_hook(data, None, None) or {}


async def _asked_again(gw, failed="dep-A", cid="req-1"):
    with pytest.raises(Exception) as ei:
        await gw.router._core._custom_strategy.async_get_available_deployment(
            CLAUDE,
            request_kwargs={"litellm_call_id": cid, "metadata": {"previous_models": [{"deployment_id": failed}]}},
        )
    return ei.value


async def test_overloaded_provider_is_named_not_no_room(gw):
    await call(gw)
    e = litellm.InternalServerError(message="AnthropicException - Overloaded", llm_provider="anthropic", model="m")
    await _fails(gw, e)
    got = await _asked_again(gw)
    assert (got.code, got.message) == ("503", "Overloaded")  # a Responses client
    assert "retry-after" not in await _answered(gw, got) and "retry-after" not in got.headers  # closes no account


async def test_one_failed_attempt_reported_twice_counts_once(gw):
    await call(gw)
    for _ in range(2):  # the inner chat call and the Messages route around it
        await _fails(gw, litellm.RateLimitError(message="x", llm_provider="openai", model="m"))
    assert await gw.r.hget(keys.cooldown(account_id="A"), "streak_429") == "1"


async def test_a_dropped_connection_is_tried_once_more_on_the_same_account(gw):
    await call(gw)

    def drop():
        e = litellm.InternalServerError(
            message="OpenAIException - Server disconnected", llm_provider="openai", model="m"
        )
        e.litellm_response_headers = None
        return e

    async def fails(e):
        data = {"metadata": {"model_info": {"id": "dep-A"}}, "litellm_call_id": "req-1"}
        await gw.h.async_post_call_failure_deployment_hook(data, e, "x")

    await fails(drop())
    again = {"litellm_call_id": "req-1", "metadata": {"previous_models": [{"deployment_id": "dep-A"}]}}
    pick = gw.router._core._custom_strategy.async_get_available_deployment
    assert (await pick(CLAUDE, request_kwargs=again))["model_info"]["id"] == "dep-A"
    assert await gw.r.hget(keys.cooldown(account_id="A"), "until_ms") is None
    await fails(drop())  # a second time: a failure like any other
    got = await _asked_again(gw)
    assert "Server disconnected" in got.message and await gw.r.hget(keys.cooldown(account_id="A"), "until_ms")


async def test_used_up_credit_is_named_with_the_next_opening(gw):
    await call(gw)
    e = litellm.RateLimitError(message="insufficient_quota: add credit", llm_provider="openai", model="m")
    await _fails(gw, e)
    got = await _asked_again(gw)
    assert (got.code, got.message) == ("429", "insufficient_quota: add credit")
    assert "retry-after" not in got.headers  # LiteLLM would sleep it out before answering
    assert int((await _answered(gw, got))["retry-after"]) >= 1 and int(got.headers["retry-after"]) >= 1
    assert failure.classify(got).origin is Origin.PROVIDER  # the request counts as the provider's failure


async def test_the_error_litellm_answers_with_is_cleaned_too(gw):
    """LiteLLM hands the deployment hook a copy; the answer is built from the original."""
    await call(gw)
    e = litellm.InternalServerError(message="bad key gsk_" + "a1" * 20, llm_provider="groq", model="m")
    await gw.h.async_post_call_failure_hook({"litellm_call_id": "req-1"}, e, None)
    assert "gsk_" not in str(e) + e.message


@pytest.mark.parametrize("cid", ["x|shared:other", "a@b", "a b", "x" * 257])
async def test_a_call_id_that_could_name_another_lane_is_refused(gw, cid):
    with pytest.raises(Exception) as ei:
        await gw.h.async_pre_call_hook(key(), None, request(cid), "aresponses")
    assert ei.value.code == "400" and "x-litellm-call-id" in ei.value.message


async def test_a_single_failure_carries_the_end_of_its_cooldown(gw):
    """With one account LiteLLM does not ask the strategy again."""
    await call(gw)
    e = litellm.RateLimitError(message="slow down", llm_provider="openai", model="m")
    await _fails(gw, e)
    assert int((await _answered(gw, e))["retry-after"]) >= 1


async def test_no_provider_asked_stays_no_room(gw):
    await gw.r.hset(keys.cooldown(account_id="A"), "until_ms", gw.seed_now + 1_200_000)
    with pytest.raises(Exception) as ei:
        await call(gw)
    assert ei.value.type == "keyconnect_no_room"


async def test_reinstall_failure_is_503(gw):
    # gateway-runtime "Re-install fails"
    gw.router.fail_install = True
    with pytest.raises(Exception) as ei:
        await gw.h.async_pre_call_hook(key(), None, request(), "aresponses")
    assert ei.value.type == "keyconnect_routing_unavailable" and ei.value.code == "503"


async def test_an_install_the_router_does_not_keep_is_503(gw, monkeypatch):
    monkeypatch.setattr(gw.router, "set_custom_routing_strategy", lambda strategy: None)
    with pytest.raises(Exception) as ei:
        await gw.h.async_pre_call_hook(key(), None, request(), "aresponses")
    assert ei.value.type == "keyconnect_routing_unavailable" and ei.value.code == "503"


async def test_a_strange_strategy_is_replaced(gw):
    await call(gw)
    gw.router._core._custom_strategy = object()
    await call(gw, cid="req-2")
    assert gw.router.installs == 2 and gw.router._core._custom_strategy is gw.h.strategy


async def test_strategy_replaced_in_place_is_reinstalled(gw):
    # spike 2.3: a routing_strategy write resets the selector without a new Router object
    await call(gw)
    gw.router._core._custom_strategy = None
    await call(gw, cid="req-2")
    assert gw.router.installs == 2


async def test_provider_429_cools_down_and_signals(gw):
    _, _ = await call(gw)
    e = litellm.RateLimitError(message="x", llm_provider="anthropic", model="m")
    e.litellm_response_headers = {}  # failed_deployment_id is stamped only after this hook (spike 2.9 capture)
    await gw.h.async_post_call_failure_deployment_hook({"metadata": {"model_info": {"id": "dep-A"}}}, e, "x")
    until = int(await gw.r.hget(keys.cooldown(account_id="A"), "until_ms"))
    (sig,) = await events(gw.r, SIGNAL_STREAM)
    assert sig.kind == "cooldown" and sig.until_ms == until and sig.streak_429 == 1


async def test_refresh_asked_once_per_60s(gw):
    # 3.27 (E129): second 401 inside 60 s -> no new ask (the NX key expires after 60 s)
    e = litellm.AuthenticationError(message="expired", llm_provider="anthropic", model="m")
    e.failed_deployment_id, e.litellm_response_headers = "dep-A", {}
    await gw.h.async_post_call_failure_deployment_hook({}, e, "aresponses")
    await gw.h.async_post_call_failure_deployment_hook({}, e, "aresponses")
    sigs = await events(gw.r, SIGNAL_STREAM)
    assert [s.kind for s in sigs] == ["refresh"]
    assert 59 <= await gw.r.ttl(keys.refresh_requested(account_id="A")) <= 60
    await gw.r.delete(keys.refresh_requested(account_id="A"))  # 61 s later the key has expired
    await gw.h.async_post_call_failure_deployment_hook({}, e, "aresponses")
    assert len(await events(gw.r, SIGNAL_STREAM)) == 2


async def test_retry_excludes_failed_deployment_and_moves_the_hold(gw, seed):
    # spike 2.2 + quota "Strategy picks another account"
    await seed.account(gw.r, "B", "kenji", "platform", [CLAUDE], windows=(("5h", 50.0),))
    gw.router.deployments_.append(dep("dep-B"))
    await call(gw)
    retry = {"litellm_call_id": "req-1", "metadata": {"previous_models": [{"deployment_id": "dep-A"}]}}
    chosen = await gw.h.route(CLAUDE, retry)
    assert chosen["model_info"]["id"] == "dep-B"
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0
    assert list(await gw.r.hgetall(keys.account_reservations(account_id="B"))) == ["req-1"]


@pytest.mark.parametrize("status", [400, 403, 404, 413, 422])
async def test_no_retry_after_a_non_retryable_provider_answer(gw, seed, status):
    # 3.22 (E108): only 401, 429, 5xx and timeouts are retried; the strategy re-raises the provider's error
    await seed.account(gw.r, "B", "kenji", "platform", [CLAUDE], windows=(("5h", 50.0),))
    gw.router.deployments_.append(dep("dep-B"))
    await call(gw)
    e = litellm.APIError(status_code=status, message="nope", llm_provider="anthropic", model="m")
    e.litellm_response_headers = {}
    await gw.h.async_post_call_failure_deployment_hook(
        {"litellm_call_id": "req-1", "metadata": {"model_info": {"id": "dep-A"}}}, e, "x"
    )
    retry = {"litellm_call_id": "req-1", "metadata": {"previous_models": [{"deployment_id": "dep-A"}]}}
    with pytest.raises(litellm.APIError) as got:
        await gw.h.route(CLAUDE, retry)
    assert got.value is e
    assert await gw.r.hlen(keys.account_reservations(account_id="B")) == 0


@pytest.mark.parametrize("status", [401, 408, 429, 500, 502, 503, 504])
async def test_retry_after_a_retryable_provider_answer(gw, seed, status):
    await seed.account(gw.r, "B", "kenji", "platform", [CLAUDE], windows=(("5h", 50.0),))
    gw.router.deployments_.append(dep("dep-B"))
    await call(gw)
    e = litellm.APIError(status_code=status, message="nope", llm_provider="anthropic", model="m")
    e.litellm_response_headers = {}
    await gw.h.async_post_call_failure_deployment_hook(
        {"litellm_call_id": "req-1", "metadata": {"model_info": {"id": "dep-A"}}}, e, "x"
    )
    retry = {"litellm_call_id": "req-1", "metadata": {"previous_models": [{"deployment_id": "dep-A"}]}}
    assert (await gw.h.route(CLAUDE, retry))["model_info"]["id"] == "dep-B"


async def test_e219_provider_401_reaches_the_client_when_no_other_account_serves(gw):
    # 6.23 (E219) / gateway-runtime "Refresh rate limit": the retry after a 401 finds no other account with room;
    # the client gets the provider's 401 (refresh asked in the background), not a keyconnect_no_room 429
    await call(gw)
    e = litellm.AuthenticationError(message="expired", llm_provider="anthropic", model="m")
    e.litellm_response_headers = {}
    await gw.h.async_post_call_failure_deployment_hook(
        {"litellm_call_id": "req-1", "metadata": {"model_info": {"id": "dep-A"}}}, e, "x"
    )
    retry = {"litellm_call_id": "req-1", "metadata": {"previous_models": [{"deployment_id": "dep-A"}]}}
    for _ in range(2):  # LiteLLM may re-invoke again: still the provider's 401
        with pytest.raises(litellm.AuthenticationError) as got:
            await gw.h.route(CLAUDE, retry)
        assert got.value is e
    assert [s.kind for s in await events(gw.r, SIGNAL_STREAM)] == ["refresh"]


# ---------------------------------------------------------------- per-(account, model) refusals (Claude subscription)
HAIKU5, HAIKU4 = "anthropic/claude-haiku-5-5", "anthropic/claude-haiku-4-5"
REFUSAL_BODY = '{"type":"error","error":{"type":"rate_limit_error","message":"Error"}}'


def model_refusal():
    """Anthropic's live answer to a Claude Max token for claude-haiku-5-5 without Claude Code's identity block."""
    e = litellm.RateLimitError(message=f"AnthropicException - {REFUSAL_BODY}", llm_provider="anthropic", model="m")
    e.litellm_response_headers = {}  # no anthropic-ratelimit-unified-* headers
    return e


async def call_model(gw, model, cid):
    data = {**request(cid), "model": model}
    await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    return await gw.h.route(model, {"litellm_call_id": cid})


async def fail_model(gw, cid, dep_id="dep-A"):
    await gw.h.async_post_call_failure_deployment_hook(
        {"litellm_call_id": cid, "metadata": {"model_info": {"id": dep_id}}}, model_refusal(), "x"
    )


@pytest.fixture
async def claude_max(gw, seed):
    await gw.r.hset(keys.account(account_id="A"), "quota_headers", "anthropic_unified")
    await gw.r.sadd(keys.account_models(account_id="A"), HAIKU5, HAIKU4)
    return gw


async def test_model_refusal_cools_only_that_model(claude_max, caplog):
    gw = claude_max
    caplog.set_level("WARNING", logger="keyconnect")
    await call_model(gw, HAIKU5, "req-1")
    await fail_model(gw, "req-1")
    assert await gw.r.exists(keys.cooldown(account_id="A")) == 0  # the account is not cooled down
    stored = json.loads(await gw.r.hget(keys.cooldown_model(account_id="A"), HAIKU5))
    assert stored["until_ms"] == gw.seed_now + 30_000 and stored["message"] == "Error"
    assert [s.kind for s in await events(gw.r, SIGNAL_STREAM)] == []  # no account cooldown signal (persisted)
    # operators see the provider's error type and message (secrets scrubbed only)
    assert "type=rate_limit_error" in caplog.text and "message='Error'" in caplog.text and "model=" in caplog.text
    # another model on the same account keeps working
    assert (await call_model(gw, HAIKU4, "req-2"))["model_info"]["id"] == "dep-A"


async def test_model_refusal_retry_goes_to_another_account(claude_max, seed):
    gw = claude_max
    await seed.account(gw.r, "B", "kenji", "platform", [HAIKU5], windows=(("5h", 50.0),))
    gw.router.deployments_.append(dep("dep-B"))
    await call_model(gw, HAIKU5, "req-1")
    await fail_model(gw, "req-1")
    retry = {"litellm_call_id": "req-1", "metadata": {"previous_models": [{"deployment_id": "dep-A"}]}}
    assert (await gw.h.route(HAIKU5, retry))["model_info"]["id"] == "dep-B"


async def test_every_candidate_refused_the_model_client_gets_the_provider_error(claude_max):
    # the retry finds no other account: the client gets Anthropic's 429 and message, not keyconnect_no_room
    gw = claude_max
    await call_model(gw, HAIKU5, "req-1")
    await fail_model(gw, "req-1")
    retry = {"litellm_call_id": "req-1", "metadata": {"previous_models": [{"deployment_id": "dep-A"}]}}
    for _ in range(2):
        with pytest.raises(litellm.RateLimitError) as got:
            await gw.h.route(HAIKU5, retry)
        assert "rate_limit_error" in str(got.value) and "keyconnect" not in str(got.value)
    # a later request inside the model cooldown: the stored provider error again, with Retry-After
    with pytest.raises(litellm.RateLimitError) as got:
        await call_model(gw, HAIKU5, "req-3")
    assert REFUSAL_BODY in str(got.value)
    assert got.value.response.status_code == 429 and got.value.response.headers["retry-after"] == "30"
    assert "keyconnect_no_room" not in str(got.value)


async def test_window_exhaustion_still_cools_the_account(claude_max):
    gw = claude_max
    await call_model(gw, HAIKU5, "req-1")
    e = model_refusal()
    e.litellm_response_headers = {"anthropic-ratelimit-unified-status": "rejected"}
    await gw.h.async_post_call_failure_deployment_hook(
        {"litellm_call_id": "req-1", "metadata": {"model_info": {"id": "dep-A"}}}, e, "x"
    )
    assert int(await gw.r.hget(keys.cooldown(account_id="A"), "until_ms")) > gw.seed_now
    assert await gw.r.exists(keys.cooldown_model(account_id="A")) == 0
    with pytest.raises(Exception, match="No account with room") as got:
        await call_model(gw, HAIKU4, "req-2")  # the whole account is closed
    assert got.value.type == "keyconnect_no_room"


# ---------------------------------------------------------------- Claude Code compat through the deployment hook
OAT_KW = {"model": "anthropic/claude-haiku-5-5", "api_key": "sk-ant-oat01-x", "system": "Be brief.", "messages": []}


async def test_deployment_hook_applies_claude_code_compat(gw):
    out = await gw.h.async_pre_call_deployment_hook(dict(OAT_KW), "anthropic_messages")
    assert out["system"][0]["text"].startswith("You are Claude Code")
    assert out["extra_headers"]["x-app"] == "cli"
    # API-key deployment: no compat, only the prompt-cache breakpoint (gateway-runtime "Prompt caching on Anthropic
    # requests")
    api = await gw.h.async_pre_call_deployment_hook({**OAT_KW, "api_key": "sk-ant-api03-x"}, "anthropic_messages")
    assert api == {**OAT_KW, "api_key": "sk-ant-api03-x", "cache_control": {"type": "ephemeral"}}


async def test_deployment_hook_skips_claude_code_clients(gw):
    data = {**request("req-cc", path="/v1/messages"), "model": CLAUDE}
    data["proxy_server_request"]["headers"] = {"user-agent": "claude-cli/2.1.327 (external, cli)"}
    await gw.h.async_pre_call_hook(key(), None, data, "anthropic_messages")
    kw = {**OAT_KW, "litellm_call_id": "req-cc"}
    assert await gw.h.async_pre_call_deployment_hook(kw, "anthropic_messages") == {
        **kw,
        "cache_control": {"type": "ephemeral"},
    }  # no compat; only the prompt-cache breakpoint, since this body carries none


async def test_compat_config_change_applies_without_reconnect(gw, monkeypatch):
    from keyconnect_plugin.compat import claude_code

    monkeypatch.setattr(hooks, "COMPAT_TTL_S", 0)
    assert await gw.h.async_pre_call_deployment_hook(dict(OAT_KW), "anthropic_messages") is not None
    off = claude_code.to_json(claude_code.parse({"enabled": False}))
    await gw.r.set(keys.cfg_compat(), off)
    out = await gw.h.async_pre_call_deployment_hook(dict(OAT_KW), "anthropic_messages")
    assert "extra_headers" not in out and out["cache_control"] == {"type": "ephemeral"}  # compat off, caching stays
    s = claude_code.to_json(claude_code.parse({"version": "2.2.0"}))
    await gw.r.set(keys.cfg_compat(), s)
    out = await gw.h.async_pre_call_deployment_hook(dict(OAT_KW), "anthropic_messages")
    assert out["extra_headers"]["user-agent"] == "claude-cli/2.2.0 (external, cli)"
    await gw.r.set(keys.cfg_compat(), "{not json")  # a broken mirror keeps the last good settings
    out = await gw.h.async_pre_call_deployment_hook(dict(OAT_KW), "anthropic_messages")
    assert out["extra_headers"]["user-agent"] == "claude-cli/2.2.0 (external, cli)"


async def test_degraded_when_ledger_unavailable(gw, seed, monkeypatch, caplog):
    await seed.account(gw.r, "OWN", "priya", "platform", [CLAUDE], windows=(("5h", 90.0),))
    gw.router.deployments_.append(dep("dep-OWN"))
    await gw.h.copy.refresh(gw.r)
    from keyconnect_plugin import state
    from keyconnect_plugin.ledger.client import LedgerUnavailable

    async def down(*a, **kw):
        raise LedgerUnavailable("TimeoutError")

    monkeypatch.setattr(state, "load_caller", down)
    data = request()
    await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    chosen = await gw.h.route(CLAUDE, {"litellm_call_id": "req-1"})
    assert chosen["model_info"]["id"] == "dep-OWN"
    assert "shared sources disabled" in caplog.text


async def _race(gw, monkeypatch, amount, now, times=1):
    """Another request's hold lands on A between the strategy's read and its reserve (`times` reads)."""
    real, n = hooks.state.load, {"left": times}

    async def load(*a, **kw):
        snap = await real(*a, **kw)
        if n["left"]:
            n["left"] -= 1
            await gw.h.ledger.reserve(f"race-{n['left']}", "A", "maya", "spare", amount, "pct", now)
        return snap

    monkeypatch.setattr(hooks.state, "load", load)


async def test_reserve_race_within_slack_still_reserves(gw, monkeypatch, seed):
    # 7.52 (P201) logic: limit 60, used 10, 0.5 reservation -> 49.5 of holds may land meanwhile
    await _race(gw, monkeypatch, 1.0, seed.NOW)
    _, chosen = await call(gw)
    assert chosen["model_info"]["id"] == "dep-A"
    assert "req-1" in await gw.r.hgetall(keys.account_reservations(account_id="A"))


async def test_reserve_race_past_the_limit_decides_again_and_refuses(gw, monkeypatch, seed):
    # 7.52 (P201) logic: a 49.6 hold lands after the read; the atomic reserve refuses, the fresh decision has no room
    await _race(gw, monkeypatch, 49.6, seed.NOW)
    with pytest.raises(Exception) as ei:
        await call(gw)
    assert ei.value.type == "keyconnect_no_room"
    assert "req-1" not in await gw.r.hgetall(keys.account_reservations(account_id="A"))


async def test_e239_actual_cost_replaces_the_list_price_in_the_rolling_spend(gw, seed):
    # 7.11 (E239): settled at list $0.40, actual $0.25 arrives later -> spend $0.25 (replaced), event list + actual
    await call(gw)
    resp = {"id": "resp_1", "output": [{"type": "message", "content": [{"type": "output_text", "text": "hi"}]}]}
    await gw.h.async_log_success_event({"litellm_call_id": "req-1", "response_cost": 0.40}, resp, None, None)
    assert await gw.r.zrange(keys.spend(account_id="A"), 0, -1) == ["req-1|0.4"]
    await gw.h.actual_cost("A", "req-1", 0.25, now=seed.NOW + 60_000)
    await gw.h.actual_cost("A", "req-1", 0.25, now=seed.NOW + 60_000)  # idempotent
    spend = await gw.r.zrange(keys.spend(account_id="A"), 0, -1, withscores=True)
    assert spend == [("req-1|0.25", seed.NOW)]  # same settle time: the 7-day window does not move
    (ev,) = await events(gw.r)
    assert ev.cost_list_usd == 0.40 and ev.cost_actual_usd is None
    sigs = [s for s in await events(gw.r, SIGNAL_STREAM) if s.kind == "actual_cost"]
    assert [(s.request_id, s.cost_actual_usd) for s in sigs] == [("req-1", 0.25)]


async def test_actual_cost_reported_in_the_response_is_settled_directly(gw):
    # list $0.40, provider reports usage.cost $0.25 in the answer (OpenRouter): spend $0.25, event list + actual
    await call(gw)
    resp = {"id": "resp_1", "output": [{"type": "message", "content": [{"type": "output_text", "text": "hi"}]}]}
    resp["usage"] = {"input_tokens": 10, "output_tokens": 5, "cost": 0.25}
    await gw.h.async_log_success_event({"litellm_call_id": "req-1", "response_cost": 0.40}, resp, None, None)
    assert await gw.r.zrange(keys.spend(account_id="A"), 0, -1) == ["req-1|0.25"]
    (ev,) = await events(gw.r)
    assert (ev.cost_list_usd, ev.cost_actual_usd) == (0.40, 0.25)


@pytest.fixture
def catalog(monkeypatch):
    served = {
        "gpt-4.1": {"litellm_provider": "openai"},  # LiteLLM's bare key: not an alias source
        "openai/gpt-4.1": {"litellm_provider": "openai"},
        "github-copilot/claude-sonnet-4": {"litellm_provider": "github-copilot"},
        "anthropic/claude-sonnet-4": {"litellm_provider": "anthropic"},
    }
    monkeypatch.setattr(litellm, "model_cost", served)
    return served


async def test_e163_bare_id_listed_by_one_provider_routes_prefixed(gw, catalog, seed):
    # 3.55 (E163): gpt-4.1 only under openai in the catalog, the group also has a Copilot account -> openai/gpt-4.1
    gw.router.deployments_ += [dep("dep-O", "openai/*"), dep("dep-CP", "github-copilot/*")]
    await seed.account(gw.r, "CP", "ben", "platform", ["github-copilot/gpt-4.1"], family="github-copilot")
    data = {**request(), "model": "gpt-4.1"}
    out = await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert out["model"] == "openai/gpt-4.1"
    assert gw.h.ctx["req-1"].model == "openai/gpt-4.1"


async def test_admin_short_name_routes_to_its_model(gw, catalog, seed, monkeypatch):
    """admin-plugin "Short name added": requests for "opus" route to the model the realm admin chose."""
    monkeypatch.setattr(hooks, "COMPAT_TTL_S", 0)
    gw.router.deployments_.append(dep("dep-A", "anthropic/*"))
    await gw.r.set(keys.cfg_short_names(), json.dumps({"opus": "anthropic/claude-opus-4-1"}))
    out = await gw.h.async_pre_call_hook(key(), None, {**request(), "model": "opus"}, "aresponses")
    assert out["model"] == "anthropic/claude-opus-4-1"


async def test_model_timeouts_win_over_the_route_and_drop_the_clients(gw, monkeypatch):
    """gateway-runtime "Admin timeouts applied per request": model settings become request values (they beat the
    deployment's and router_settings in LiteLLM); a client-sent timeout is dropped first (D28)."""
    monkeypatch.setattr(hooks, "COMPAT_TTL_S", 0)
    await gw.r.set(keys.cfg_model_settings(), json.dumps({"openai/o3-pro": {"stream_timeout": 300}}))
    data = {**request(), "model": "openai/o3-pro", "stream": True, "timeout": 5000, "request_timeout": 9}
    out = await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert out["stream_timeout"] == 300 and "timeout" not in out and "request_timeout" not in out


async def test_client_timeout_dropped_without_model_settings(gw, monkeypatch):
    """Scenario "Client timeout dropped": the route's deployment value, then router_settings, apply."""
    monkeypatch.setattr(hooks, "COMPAT_TTL_S", 0)
    data = {**request(), "timeout": 5000, "stream_timeout": 4000}
    out = await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert not {"timeout", "stream_timeout", "request_timeout"} & set(out)


async def test_dated_version_takes_its_alias_settings(gw, monkeypatch):
    """Scenario "Dated version inherits": `-YYYYMMDD` and `-YYYY-MM-DD` snapshots use the alias's settings."""
    monkeypatch.setattr(hooks, "COMPAT_TTL_S", 0)
    await gw.r.set(
        keys.cfg_model_settings(),
        json.dumps({"anthropic/claude-haiku-4-5": {"timeout": 120}, "openai/gpt-4o-2024-08-06": {"timeout": 90}}),
    )
    for model, want in (
        ("anthropic/claude-haiku-4-5-20251001", 120),
        ("openai/gpt-4o-2024-08-06", 90),  # its own settings win
        ("openai/gpt-4o-2024-11-20", None),  # no alias settings
    ):
        out = await gw.h.async_pre_call_hook(key(), None, {**request(), "model": model}, "aresponses")
        assert out.get("timeout") == want, model


async def test_model_settings_keep_the_last_good_value(gw, monkeypatch):
    """redis-kc down or a bad value keeps the last settings and never blocks a request."""
    monkeypatch.setattr(hooks, "COMPAT_TTL_S", 0)
    await gw.r.set(keys.cfg_model_settings(), json.dumps({"openai/o3": {"timeout": 200}}))
    m = {**request(), "model": "openai/o3"}
    assert (await gw.h.async_pre_call_hook(key(), None, dict(m), "aresponses"))["timeout"] == 200
    await gw.r.set(keys.cfg_model_settings(), "{not json")
    assert (await gw.h.async_pre_call_hook(key(), None, dict(m), "aresponses"))["timeout"] == 200

    async def down(*a, **k):
        raise ConnectionError("redis-kc down")

    monkeypatch.setattr(gw.r, "get", down)
    assert (await gw.h.async_pre_call_hook(key(), None, dict(m), "aresponses"))["timeout"] == 200


async def test_ambiguous_bare_id_is_404_naming_the_candidates(gw, catalog):
    gw.router.deployments_.append(dep("dep-CP", "github-copilot/*"))
    data = {**request(), "model": "claude-sonnet-4"}
    with pytest.raises(Exception) as ei:
        await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert (ei.value.code, ei.value.type) == ("404", "keyconnect_model_ambiguous")
    assert "anthropic/claude-sonnet-4" in ei.value.message and "github-copilot/claude-sonnet-4" in ei.value.message


async def test_prefixed_unknown_and_unserved_family_ids_unchanged(gw, catalog):
    # claude-sonnet-4 is also listed by github-copilot, but no Copilot deployment exists: not ambiguous
    data = {**request(), "model": "claude-sonnet-4"}
    assert (await gw.h.async_pre_call_hook(key(), None, data, "aresponses"))["model"] == "anthropic/claude-sonnet-4"
    for model in (CLAUDE, "no-such-model"):
        data = {**request(), "model": model}
        assert (await gw.h.async_pre_call_hook(key(), None, data, "aresponses"))["model"] == model


async def test_e182_unsupported_input_type_refused_before_routing(gw):
    # 4.17 (E182) at the hook: item 4 content input_audio to Claude -> 400 naming it, nothing reserved or routed
    data = request()
    msg = {"role": "user", "content": [{"type": "input_text", "text": "hi"}]}
    data["input"] = [msg, msg, msg, {"role": "user", "content": [{"type": "input_audio"}]}, msg]
    with pytest.raises(Exception) as ei:
        await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert (ei.value.code, ei.value.type) == ("400", "keyconnect_bad_request") and "input_audio" in ei.value.message
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0


async def test_chat_store_popped_for_claude_after_the_conversation_key(gw):
    data = {**request(path="/v1/chat/completions"), "store": False, "prompt_cache_key": "conv-1"}
    data.pop("input")
    data["messages"] = [{"role": "user", "content": "hi"}]
    out = await gw.h.async_pre_call_hook(key(), None, data, "acompletion")
    assert "store" not in out


async def test_capability_family_from_the_deployment_provider_for_alias_groups(gw):
    gw.router.deployments_ = [{"model_name": "kc-model-x", "litellm_params": {"model": "anthropic/C-1"}}]
    assert hooks._family_of("kc-model-x") == "anthropic"
    assert hooks._family_of("google/gemini-2.5-pro") == "google"
    gw.router.deployments_ = []
    assert hooks._family_of("kc-model-y") is None


async def settle(gw, cid="req-1", cost=0.42, usage=None):
    resp = {
        "id": f"resp_{cid}",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "hi"}]}],
        "usage": usage or {"input_tokens": 10, "output_tokens": 5},
    }
    await gw.h.async_log_success_event({"litellm_call_id": cid, "response_cost": cost}, resp, None, None)


async def other_conversation(gw, cid):
    data = {**request(cid), "input": [{"role": "user", "content": f"another conversation {cid}"}]}
    await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    await gw.h.route(CLAUDE, {"litellm_call_id": cid})


async def test_e337_gift_event_names_the_giver_and_others_not(gw, seed):
    # 9.5 (E337): the request event carries `gift_giver_id` (the account owner) on a gift row only
    await gw.r.sadd(keys.account_gifts(account_id="A"), "g1")
    await gw.r.hset(keys.gift(gift_id="g1"), mapping={"receiver": "priya", "amount": "50", "status": "active"})
    await seed.user(gw.r, "priya", "platform", queue=["gift:g1"])
    await call(gw, "req-g")
    await settle(gw, "req-g")
    await seed.user(gw.r, "priya", "platform", queue=["spare"])
    await other_conversation(gw, "req-s")
    await settle(gw, "req-s")
    gift, spare = await events(gw.r)
    assert (gift.source, gift.gift_id, gift.gift_giver_id, gift.group_id) == ("gift", "g1", "ben", "platform")
    assert (spare.source, spare.gift_giver_id, spare.group_id) == ("spare", None, "platform")


async def test_pinned_turn_is_flagged_kept_or_moved(gw, seed):
    # 9.5: `pinned` = the turn carried a pin (sticky hit-rate denominator), `sticky` = it kept its account
    data = request("req-p")
    await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    await gw.h.ledger.pin("hashed-key", gw.h.ctx["req-p"].conv, "A", CLAUDE, seed.NOW)
    await gw.h.route(CLAUDE, {"litellm_call_id": "req-p"})
    await settle(gw, "req-p")
    await other_conversation(gw, "req-n")  # no pin on this conversation key
    await settle(gw, "req-n")
    kept, fresh = await events(gw.r)
    assert (kept.pinned, kept.sticky) == (True, True)
    assert (fresh.pinned, fresh.sticky) == (False, False)


@pytest.fixture
def priced(monkeypatch):
    served = {
        "claude-sonnet-4-5": {
            "litellm_provider": "anthropic",
            "input_cost_per_token": 3e-6,
            "output_cost_per_token": 15e-6,
        },
        "claude-opus-4": {
            "litellm_provider": "anthropic",
            "input_cost_per_token": 15e-6,
            "output_cost_per_token": 75e-6,
        },
        "claude-free": {"litellm_provider": "anthropic", "input_cost_per_token": 0.0},
        "gpt-big": {"litellm_provider": "openai", "input_cost_per_token": 60e-6},
        "o-max": {"litellm_provider": "openai", "input_cost_per_token": 75e-6},
        "kc_map_version": {"version": "x"},
    }
    monkeypatch.setattr(litellm, "model_cost", served)
    return served


def test_e348_unknown_price_uses_the_highest_priced_family_sibling(priced):
    # 9.16 (E348): siblings at $3, $15 and $0 per 1M input, OpenAI at $60 -> $15 (not $60, not $0), estimate
    usage = {"input": 1_000_000, "output": 0, "cache_read": 0}
    assert hooks.estimate_cost("anthropic/claude-new-9", usage) == pytest.approx(15.0)
    assert hooks.estimate_cost("anthropic/claude-sonnet-4-5", usage) is None  # priced: LiteLLM's cost stands
    assert hooks.estimate_cost("anthropic/claude-free", usage) is None  # $0 is a price (free)


def test_e3015_no_priced_sibling_uses_the_highest_price_of_any_family(priced):
    # 9.37 (E3015) L1 half: a new family with no priced model -> the highest input price across all families ($75)
    usage = {"input": 1_000_000, "output": 0, "cache_read": 0}
    assert hooks.estimate_cost("newco/model-1", usage) == pytest.approx(75.0)


def test_unknown_price_counts_cached_tokens_once(priced):
    # input tokens include the cached ones: (input - cached) x input + cached x cache-read + output x output
    priced["claude-opus-4"]["cache_read_input_token_cost"] = 1.5e-6
    usage = {"input": 1_000_000, "output": 100_000, "cache_read": 400_000}
    want = 600_000 * 15e-6 + 400_000 * 1.5e-6 + 100_000 * 75e-6  # 9 + 0.6 + 7.5
    assert hooks.estimate_cost("anthropic/claude-new-9", usage) == pytest.approx(want)
    # sibling without a cache price: cached tokens at the input price, still once
    usage = {"input": 1_000_000, "output": 0, "cache_read": 400_000}
    assert hooks.estimate_cost("newco/model-1", usage) == pytest.approx(75.0)


async def test_unknown_model_cost_is_recorded_as_estimate(gw, priced, seed):
    await gw.r.sadd(keys.account_models(account_id="A"), "anthropic/claude-new-9")
    data = {**request("req-u"), "model": "anthropic/claude-new-9"}
    await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    await gw.h.route("anthropic/claude-new-9", {"litellm_call_id": "req-u"})
    await settle(gw, "req-u", cost=0.0, usage={"input_tokens": 1_000_000, "output_tokens": 0})
    (ev,) = await events(gw.r)
    assert (ev.cost_list_usd, ev.cost_estimate) == (pytest.approx(15.0), True)
    assert await gw.r.zrange(keys.spend(account_id="A"), 0, -1) == ["req-u|15"]


@pytest.fixture
async def own_server(gw, priced, seed):
    """A person's own server with an entered price, in LiteLLM's custom price params of its deployment."""
    model = "custom_openai/fake-chat"
    await seed.account(gw.r, "OWN", "priya", "platform", [model], windows=(), plan="metered", weekly_budget_usd=1)

    def price(p_in, p_out):
        params = {"model": "custom_openai/*", "input_cost_per_token": p_in, "output_cost_per_token": p_out}
        gw.router.deployments_ = [{**dep("dep-OWN", "custom_openai/*"), "litellm_params": params}]
        priced["kc-acct-1"] = {"litellm_provider": "custom_openai", **params}  # as LiteLLM registers it

    async def ask(cid, usage, cost=99.0):
        data = {**request(cid), "model": model}
        await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
        await gw.h.route(model, {"litellm_call_id": cid})
        await settle(gw, cid, cost=cost, usage=usage)

    return SimpleNamespace(price=price, ask=ask)


async def test_entered_price_is_the_cost_and_no_estimate(gw, own_server):
    own_server.price(0.5e-6, 2e-6)
    await own_server.ask("req-e", {"input_tokens": 100_000, "output_tokens": 10_000, "cost": 7.0})
    (ev,) = await events(gw.r)
    assert ev.cost_list_usd == pytest.approx(0.07) and not ev.cost_estimate and ev.cost_actual_usd is None
    (spent,) = await gw.r.zrange(keys.spend(account_id="OWN"), 0, -1)
    assert float(spent.split("|")[1]) == pytest.approx(0.07)


async def test_free_server_passes_its_budget_also_after_dear_estimates(gw, own_server):
    """The caller's history says $41.71 a request (counted before the price was known): it must not hold that."""
    for i in range(3):
        await gw.r.lpush(keys.cost_history(user_id="priya", model="custom_openai/fake-chat"), f"{11_000 + i}|41.71")
    own_server.price(0, 0)
    for i in range(12):
        await own_server.ask(f"req-{i}", {"input_tokens": 10_000, "output_tokens": 1_000})
    assert [(e.cost_list_usd, e.cost_estimate or False) for e in await events(gw.r)] == [(0.0, False)] * 12


def test_an_entered_price_prices_no_other_account(priced):
    priced["kc-acct-1"] = {"litellm_provider": "custom_openai", "input_cost_per_token": 0.0}
    usage = {"input": 1_000_000, "output": 0, "cache_read": 0}
    assert hooks.estimate_cost("custom_openai/fake-chat", usage) == pytest.approx(75.0)


async def test_client_headers_forwarded_without_the_proxy_hops(gw):
    # 6.34 (E230) / D1: LiteLLM forwards the client's x-* and anthropic-beta headers
    # (`forward_client_headers_to_llm_api`); the X-Forwarded-* Caddy adds are the proxy's own and never forwarded
    data = request()
    data["headers"] = {
        "x-pi-session": "abc",
        "anthropic-beta": "interleaved-thinking-2025-05-14",
        "X-Forwarded-For": "203.0.113.9",
        "x-forwarded-proto": "https",
        "X-Forwarded-Host": "kc.example",
        "x-real-ip": "203.0.113.9",
    }
    out = await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert out["headers"] == {"x-pi-session": "abc", "anthropic-beta": "interleaved-thinking-2025-05-14"}


async def test_code_assist_groups_take_geminis_own_params(gw):
    # pi reasoning through a Google AI Pro account: Gemini's params (reasoning_effort, thinking) are allowed
    gw.router.deployments_ = [
        {"model_name": "google/*", "litellm_params": {"model": "kc_gemini_code_assist/gemini-2.5-pro"}}
    ]
    data = {**request(), "model": "google/gemini-2.5-pro", "allowed_openai_params": ["seed"]}
    out = await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert {"reasoning_effort", "thinking", "seed"} <= set(out["allowed_openai_params"])
    gw.router.deployments_ = [dep("dep-A")]
    out = await gw.h.async_pre_call_hook(key(), None, request("req-2"), "aresponses")
    assert "allowed_openai_params" not in out


async def test_codex_client_metadata_forwarded_through_extra_body(gw):
    # "No parameter dropping in LiteLLM": LiteLLM's Responses path drops a top-level `client_metadata` (Codex sends
    # it every turn); the hook moves it into `extra_body`, which LiteLLM merges into the upstream body unchanged
    meta = {"x-codex-turn-metadata": '{"turn":1}'}
    data = {**request(), "client_metadata": meta, "extra_body": {"other": 1}}
    out = await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert "client_metadata" not in out and out["extra_body"] == {"other": 1, "client_metadata": meta}


async def test_response_cache_off_on_every_request(gw):
    # 5.4: LiteLLM's response cache cannot be turned off at runtime; every KeyConnect request carries the
    # request-level controls (no cached answer served, none stored), whatever the client sent
    data = {**request(), "cache": {"no-cache": False, "ttl": 60}}
    out = await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert out["cache"] == {"ttl": 60, "no-cache": True, "no-store": True}


async def test_e322_previous_response_of_another_group_is_refused_409(gw, seed):
    # 5.37 (E322): R1 was answered in "platform"; after priya moves to "data" a turn naming R1 gets a clear 409
    # (never dropped or rewritten silently; LiteLLM would answer its own 403)
    await call(gw)
    await settle(gw)
    assert await gw.r.get(keys.pin_response_group(response_id="resp_req-1")) == "platform"
    data = {**request("req-2"), "previous_response_id": "resp_req-1"}
    await gw.h.async_pre_call_hook(key(), None, dict(data), "aresponses")  # same group: fine
    await seed.user(gw.r, "priya", "data")
    with pytest.raises(Exception) as ei:
        await gw.h.async_pre_call_hook(key(), None, {**data, "litellm_call_id": "req-3"}, "aresponses")
    assert (ei.value.code, ei.value.type) == ("409", "keyconnect_conversation_moved")
    assert ei.value.message == "This conversation started in another group. Start a new conversation."
    assert await gw.r.exists(keys.cooldown(account_id="A")) == 0


IMAGE = {"type": "image_generation_call", "id": "ig_1", "status": "completed", "result": "aGVsbG8="}


async def test_e184_unrepresentable_item_ends_a_messages_stream_with_an_error(gw):
    # 4.19: the chat bridge drops an item it has no form for; the deployment hook sees the upstream Responses event,
    # the iterator hook ends the client's stream with the refusal (LiteLLM: Messages `error` event), no message_stop
    data, _ = await call(gw, stream=True, path="/v1/messages")
    inner = {"input": [], "litellm_params": {"litellm_call_id": "req-1"}}

    async def upstream():
        yield b"event: content_block_start\ndata: {}\n\n"
        ev = {"type": "response.output_item.added", "output_index": 2, "item": IMAGE}
        assert await gw.h.async_post_call_streaming_deployment_hook(inner, ev, None) is None  # chunk unchanged
        # LiteLLM reads ahead: chunks already made from earlier items still reach the client; the end does not
        yield b"event: content_block_delta\ndata: {}\n\n"
        yield b"event: message_delta\ndata: {}\n\nevent: message_stop\ndata: {}\n\n"

    got = []
    with pytest.raises(Exception) as ei:
        async for chunk in gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data):
            got.append(chunk)
    assert len(got) == 2 and ei.value.type == "keyconnect_unrepresentable_item" and ei.value.code == "502"
    assert "image_generation_call" in ei.value.message
    await asyncio.sleep(0)
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0
    (ev,) = await events(gw.r)
    assert (ev.status_class, ev.http_status, ev.error_type) == (
        "gateway_refusal",
        502,
        "keyconnect_unrepresentable_item",
    )


async def test_e184_unrepresentable_item_without_streaming_is_an_error_object(gw):
    data, _ = await call(gw, path="/v1/messages")
    whole = {"id": "resp_1", "object": "response", "output": [{"type": "message", "content": []}, IMAGE]}
    assert await gw.h.async_post_call_success_deployment_hook({"litellm_call_id": "req-1"}, whole, None) is None
    answer = {"type": "message", "content": [{"type": "text", "text": "first"}]}
    with pytest.raises(Exception) as ei:
        await gw.h.async_post_call_success_hook(data, key(), answer)
    assert ei.value.type == "keyconnect_unrepresentable_item" and "image_generation_call" in ei.value.message
    await gw.h.async_log_success_event({"litellm_call_id": "req-1", "response_cost": 0.1}, answer, None, None)
    (ev,) = await events(gw.r)
    assert (ev.status_class, ev.error_type) == ("gateway_refusal", "keyconnect_unrepresentable_item")
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0


async def test_responses_clients_get_every_item(gw):
    data, _ = await call(gw, stream=True)  # /v1/responses
    ev = {"type": "response.output_item.added", "output_index": 0, "item": IMAGE}
    await gw.h.async_post_call_streaming_deployment_hook({"litellm_params": {"litellm_call_id": "req-1"}}, ev, None)

    async def upstream():
        yield {"choices": [{"delta": {"content": "a"}}]}
        yield {"choices": [{"delta": {}, "finish_reason": "stop"}]}

    got = [c async for c in gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data)]
    assert len(got) == 2


async def test_e184_fast_stream_logged_before_the_iterator_hook_still_ends_with_the_error(gw):
    # chat bridge: LiteLLM reads the whole short stream (and logs it) before the client's iterator hook starts
    data, _ = await call(gw, stream=True, path="/v1/chat/completions")
    ev = {"type": "response.output_item.done", "output_index": 0, "item": IMAGE}
    await gw.h.async_post_call_streaming_deployment_hook({"litellm_params": {"litellm_call_id": "req-1"}}, ev, None)
    await gw.h.async_log_success_event({"litellm_call_id": "req-1", "response_cost": 0.1}, {"choices": []}, None, None)

    async def upstream():
        yield {"choices": [{"delta": {}, "finish_reason": "stop"}]}

    with pytest.raises(Exception) as ei:
        async for _ in gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data):
            pass
    assert ei.value.type == "keyconnect_unrepresentable_item"
    (ev,) = await events(gw.r)
    assert (ev.error_type, ev.account_id) == ("keyconnect_unrepresentable_item", "A")  # the provider answered


class _RawParser:
    """Stands in for LiteLLM's Anthropic / Gemini stream parser: `chunk_parser` is called once per raw event."""

    def chunk_parser(self, chunk):
        return {"parsed": chunk.get("type")}


async def test_responses_stream_from_anthropic_with_an_unmapped_block_ends_with_the_error(gw):
    # spec "Unrepresentable item in a Responses stream": LiteLLM's Anthropic parser drops the block; the plugin sees
    # the raw events through the parser LiteLLM hands to `log_post_api_call`, the terminal event is never sent
    data, _ = await call(gw, stream=True)  # /v1/responses
    parser = _RawParser()
    gw.h.log_post_api_call({"litellm_call_id": "req-1", "original_response": parser}, None, None, None)

    class Ev:
        def __init__(self, t):
            self.type = t

    async def upstream():
        assert parser.chunk_parser({"type": "content_block_start", "content_block": {"type": "text"}}) == {
            "parsed": "content_block_start"
        }
        yield Ev("response.output_text.delta")
        parser.chunk_parser({"type": "content_block_start", "content_block": {"type": "container_upload"}})
        yield Ev("response.output_item.done")
        yield Ev("response.completed")

    got = []
    with pytest.raises(Exception) as ei:
        async for chunk in gw.h.async_post_call_streaming_iterator_hook(key(), upstream(), data):
            got.append(chunk)
    assert [c.type for c in got] == ["response.output_text.delta", "response.output_item.done"]
    assert ei.value.type == "keyconnect_unrepresentable_item" and "container_upload" in ei.value.message
    assert "Use the" not in ei.value.message
    (ev,) = await events(gw.r)
    assert (ev.status_class, ev.error_type) == ("gateway_refusal", "keyconnect_unrepresentable_item")


async def test_responses_answer_from_anthropic_with_an_unmapped_block_is_an_error_object(gw):
    data, _ = await call(gw)
    raw = {"type": "message", "content": [{"type": "text", "text": "a"}, {"type": "container_upload"}]}
    gw.h.log_post_api_call({"litellm_call_id": "req-1", "original_response": json.dumps(raw)}, None, None, None)
    with pytest.raises(Exception) as ei:
        await gw.h.async_post_call_success_hook(data, key(), {"object": "response", "output": [{"type": "message"}]})
    assert ei.value.type == "keyconnect_unrepresentable_item" and "container_upload" in ei.value.message


async def test_mapped_raw_blocks_and_native_messages_clients_pass(gw):
    data, _ = await call(gw)
    raw = {"type": "message", "content": [{"type": "text", "text": "a"}, {"type": "thinking"}]}
    gw.h.log_post_api_call({"litellm_call_id": "req-1", "original_response": json.dumps(raw)}, None, None, None)
    gw.h.log_post_api_call({"litellm_call_id": "req-1", "original_response": "not json"}, None, None, None)
    answer = {"object": "response", "output": [{"type": "message", "content": [{"text": "a"}]}]}
    assert await gw.h.async_post_call_success_hook(data, key(), answer) is answer
    # a /v1/messages client on Anthropic is passed through natively: every block reaches it
    data, _ = await call(gw, cid="req-2", path="/v1/messages")
    raw = {"type": "message", "content": [{"type": "container_upload"}]}
    gw.h.log_post_api_call({"litellm_call_id": "req-2", "original_response": json.dumps(raw)}, None, None, None)
    assert "req-2" not in gw.h.dropped and "req-1" not in gw.h.dropped


async def test_messages_client_on_gemini_with_an_unmapped_part_is_refused(gw):
    # LiteLLM serves /v1/messages on Gemini through its chat adapter, which drops the part too
    data, _ = await call(gw, path="/v1/messages")
    raw = {"candidates": [{"content": {"parts": [{"text": "a"}, {"codeExecutionResult": {"output": "1"}}]}}]}
    gw.h.log_post_api_call({"litellm_call_id": "req-1", "original_response": json.dumps(raw)}, None, None, None)
    with pytest.raises(Exception) as ei:
        await gw.h.async_post_call_success_hook(data, key(), {"type": "message", "content": [{"type": "text"}]})
    assert "codeExecutionResult" in ei.value.message


class _CountingMap(dict):
    scans = 0

    def items(self):
        type(self).scans += 1
        return super().items()

    def __iter__(self):
        type(self).scans += 1
        return super().__iter__()

    def values(self):
        type(self).scans += 1
        return super().values()


def test_served_map_scanned_once_per_map(monkeypatch, priced):
    # routing latency budget (3.77 / 7.56): the unknown-price estimate and bare-id aliases index the served map once
    # per loaded map, not per request (a ~15k-entry scan per request was the plugin's largest CPU cost)
    served = _CountingMap({**priced, "anthropic/claude-x": {"litellm_provider": "anthropic"}})
    monkeypatch.setattr(litellm, "model_cost", served)
    usage = {"input": 1_000_000, "output": 0, "cache_read": 0}
    for _ in range(3):
        assert hooks.estimate_cost("anthropic/claude-new-9", usage) == pytest.approx(15.0)
        assert hooks.bare_to_prefixed("claude-x", {"anthropic"}) == "anthropic/claude-x"
    assert _CountingMap.scans <= 1
    reloaded = {**priced, "anthropic/claude-opus-9": {"litellm_provider": "anthropic", "input_cost_per_token": 30e-6}}
    monkeypatch.setattr(litellm, "model_cost", reloaded)  # a reload replaces the map: the next call sees it
    assert hooks.estimate_cost("anthropic/claude-new-9", usage) == pytest.approx(30.0)
    assert hooks.bare_to_prefixed("claude-opus-9") == "anthropic/claude-opus-9"
    reloaded["openai/claude-opus-9"] = {"litellm_provider": "openai"}  # registered in place: length changes
    with pytest.raises(Exception, match="Several providers"):
        hooks.bare_to_prefixed("claude-opus-9")


async def test_only_source_with_expired_token_waits_for_the_refresh(gw, monkeypatch):
    """subscription-accounts "Expired on first use, no other source": the first request after an idle night found
    the only account's token expired and got keyconnect_no_room (staging, Nov 2026). With no other source the
    strategy asks the refresh, waits for the new token (at most REFRESH_WAIT_S) and serves the request."""
    monkeypatch.setattr(hooks, "REFRESH_WAIT_S", 3.0)
    await gw.r.hset(keys.account(account_id="A"), "token_expires_ms", gw.seed_now - 60_000)

    async def api_refreshes():  # keyconnect-api: `/model/update` (LiteLLM rebuilds its deployments), then the mirror
        await asyncio.sleep(0.3)
        await gw.r.hset(keys.account(account_id="A"), "token_expires_ms", gw.seed_now + 8 * 3600_000)
        await asyncio.sleep(0.3)  # another replica wrote the mirror; this replica's router syncs a moment later
        fresh = dep("dep-A")
        fresh["litellm_params"]["api_key"] = "new-token"
        fresh["model_info"]["kc_token_expires"] = gw.seed_now + 8 * 3600_000
        gw.router.deployments_ = [fresh, dep("dep-R")]

    refresh = asyncio.create_task(api_refreshes())
    t0 = time.perf_counter()
    _, chosen = await call(gw)
    await refresh
    assert chosen["model_info"]["id"] == "dep-A"
    assert chosen["litellm_params"].get("api_key") == "new-token"  # the rebuilt deployment, not the one seen first
    assert 0.5 < time.perf_counter() - t0 < 3.0
    assert [s.kind for s in await events(gw.r, SIGNAL_STREAM)] == ["refresh"]


async def test_only_source_whose_refresh_does_not_come_is_refused_after_the_wait(gw, monkeypatch):
    monkeypatch.setattr(hooks, "REFRESH_WAIT_S", 0.5)
    await gw.r.hset(keys.account(account_id="A"), "token_expires_ms", gw.seed_now - 60_000)
    t0 = time.perf_counter()
    with pytest.raises(Exception, match="No account with room"):
        await call(gw)
    assert 0.4 < time.perf_counter() - t0 < 2.0


GATEWAY_MCP = (
    {"type": "mcp", "server_url": "litellm_proxy", "server_label": "all"},
    {"type": "mcp", "server_url": "litellm_proxy/mcp/github", "server_label": "github"},
    {"type": "mcp", "server_url": "https://gateway.kc.example.com/mcp/github", "server_label": "github"},
)


@pytest.mark.parametrize("tool", GATEWAY_MCP)
@pytest.mark.parametrize(
    ("path", "call_type"),
    [("/v1/responses", "aresponses"), ("/v1/chat/completions", "acompletion"), ("/v1/messages", "anthropic_messages")],
)
async def test_mcp_tools_run_by_the_gateway_refused_in_every_dialect(gw, tool, path, call_type):
    # edge-route-contract "LiteLLM MCP only for admins" (8.14): a member key cannot make LiteLLM call its MCP servers
    data = {**request(path=path), "tools": [{"type": "function", "name": "f"}, tool]}
    with pytest.raises(Exception) as ei:
        await gw.h.async_pre_call_hook(key(), None, data, call_type)
    assert (ei.value.code, ei.value.type) == ("400", "keyconnect_bad_request")
    assert ei.value.message == "MCP tools run by the gateway are for admins only"
    assert await gw.r.hlen(keys.account_reservations(account_id="A")) == 0


async def test_provider_hosted_mcp_tool_and_function_tools_pass(gw):
    tools = [{"type": "function", "name": "f"}, {"type": "mcp", "server_url": "https://mcp.example.com/sse"}]
    data = {**request(), "tools": tools}
    out = await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert out["tools"] == tools


async def test_shared_provider_lane_settles_the_group_spend_and_event_source(gw, seed):
    """D18: a provider shared with all groups serves after the group's spare tokens on lane `shared:<group>`; the
    settle records the group's spend (its cap), the actual cost replaces it there too, the event says `shared`."""
    await gw.r.hset(keys.account(account_id="A"), "status", "paused")  # no spare tokens left in "platform"
    gw.router.deployments_.append(dep("dep-SH"))
    await seed.account(gw.r, "SH", "", "platform", [CLAUDE], plan="metered", windows=(), weekly_budget_usd=200)
    await gw.r.hset(keys.account(account_id="SH"), mapping={"group": "", "shared_all": "1"})
    await gw.r.hset(keys.shared_caps(account_id="SH"), mapping={"platform": "50"})
    _, chosen = await call(gw, "req-sh")
    assert chosen["model_info"]["id"] == "dep-SH"
    held = await gw.r.hgetall(keys.account_reservations(account_id="SH"))
    assert held["req-sh"].startswith("priya|shared:platform|")
    await settle(gw, "req-sh")
    group_spend = keys.shared_spend(account_id="SH", group_id="platform")
    (member,) = await gw.r.zrange(group_spend, 0, -1)
    assert member.startswith("req-sh|")
    await gw.h.actual_cost("SH", "req-sh", 0.01, shared_group="platform")
    assert await gw.r.zrange(group_spend, 0, -1) == ["req-sh|0.01"]
    (ev,) = await events(gw.r)
    assert (ev.source, ev.account_id, ev.group_id, ev.gift_id) == ("shared", "SH", "platform", None)


async def test_shared_sign_in_attributes_the_window_percent_to_the_group(gw, seed):
    """D30: a sign-in shared with all groups has no dollar budget; the settle records the group's percent of each
    window, which its cap is checked against."""
    await gw.r.hset(keys.account(account_id="A"), "status", "paused")
    gw.router.deployments_.append(dep("dep-SL"))
    await seed.account(gw.r, "SL", "", "platform", [CLAUDE], windows=(("5h", 10.0),))
    await gw.r.hset(keys.account(account_id="SL"), mapping={"group": "", "shared_all": "1"})
    await gw.r.hset(keys.shared_caps(account_id="SL"), mapping={"platform": "50"})
    _, chosen = await call(gw, "req-sl")
    assert chosen["model_info"]["id"] == "dep-SL"
    await settle(gw, "req-sl")
    reset = await gw.r.hget(keys.window(account_id="SL", window="5h"), "reset_ms")
    attr = await gw.r.hgetall(keys.attribution(account_id="SL", window="5h", reset_ms=reset))
    assert set(attr) == {"shared:platform"} and float(attr["shared:platform"]) > 0


async def test_an_account_without_quota_headers_counts_the_request_at_once(gw):
    """Z.ai, Kimi, Gemini (D1a): the settle raises the window's used percent and the caller's lane, once."""
    win = keys.window(account_id="A", window="5h")
    await gw.r.hset(win, "source", "endpoint")
    before = float(await gw.r.hget(win, "used_pct"))
    await call(gw, "req-z")
    await settle(gw, "req-z")
    assert float(await gw.r.hget(win, "used_pct")) == before + 0.5
    reset = await gw.r.hget(win, "reset_ms")
    assert await gw.r.hgetall(keys.attribution(account_id="A", window="5h", reset_ms=reset)) == {"spare:priya": "0.5"}
    assert await gw.r.zcard(keys.pending_use(account_id="A", window="5h")) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"extra_headers": {"openai-organization": "org-x"}},
        {"provider_affinity_header": "openai-organization"},
        {"organization": "org-x"},
    ],
)
async def test_a_body_cannot_set_provider_headers(gw, body):
    # on a shared account a member could otherwise pick the owner's organization
    with pytest.raises(Exception) as e:
        await gw.h.async_pre_call_hook(key(), None, {**request(), **body}, "aresponses")
    assert e.value.code == "400" and next(iter(body)) in e.value.message


async def test_only_a_client_sent_provider_specific_header_is_refused(gw):
    field = {"custom_llm_provider": "anthropic", "extra_headers": {"anthropic-beta": "x"}}
    data = {**request(), "provider_specific_header": field}  # LiteLLM's own, from Claude Code's headers
    await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    data = {**request("req-2"), "provider_specific_header": field}
    data["proxy_server_request"]["credential_fields"] = ("provider_specific_header",)
    with pytest.raises(Exception) as e:
        await gw.h.async_pre_call_hook(key(), None, data, "aresponses")
    assert e.value.code == "400"
