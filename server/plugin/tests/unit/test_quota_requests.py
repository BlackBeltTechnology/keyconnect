"""L1: request plans (Copilot) count percent of the monthly allowance with the definition's multipliers
(quota "Request plans count percent of the allowance", tasks 7.8, 7.45)."""

import json
import logging
from types import SimpleNamespace

import pytest
from keyconnect_plugin import hooks, quota
from keyconnect_plugin.events import REQUEST_STREAM, RequestEvent
from keyconnect_plugin.ledger import keys


class StubCore:
    async def _core_async_get_available_deployment(self, *a, **kw):
        return None


class StubRouter:
    def __init__(self, deployments):
        self._core, self.deployments_ = StubCore(), deployments

    def registry(self):
        return SimpleNamespace(deployments=lambda model: self.deployments_)

    def set_custom_routing_strategy(self, strategy):
        self._core.__dict__["_core_async_get_available_deployment"] = strategy.async_get_available_deployment


def dep(dep_id, model):
    return {"model_name": model, "litellm_params": {"model": model}, "model_info": {"id": dep_id}}


MULTIPLIERS = {"free-model": 0, "gpt-4.1-mini": 0.33, "gpt-4.1": 1, "claude-opus-4": 3, "o1-pro": 10}


@pytest.fixture
async def gw(redis_kc, seed, monkeypatch):
    router = StubRouter([dep("dep-C", "github-copilot/*")])
    monkeypatch.setattr(hooks, "_router", lambda: router)
    h = hooks.KeyConnectHandler()
    h._r = redis_kc
    monkeypatch.setattr(h, "_start_copy", lambda: None)

    async def now_ms():
        return seed.NOW

    monkeypatch.setattr(h, "now_ms", now_ms)
    await seed.user(redis_kc, "priya", "platform")
    models = [f"github-copilot/{m}" for m in [*MULTIPLIERS, "gpt-5-new"]]
    await seed.account(
        redis_kc,
        "C",
        "priya",
        "platform",
        models,
        plan="subscription_requests",
        family="github-copilot",
        windows=(("month", 10.0),),
        request_allowance=300,
        multipliers=json.dumps(MULTIPLIERS),
    )
    return SimpleNamespace(h=h, r=redis_kc, router=router)


async def settle(gw, model, cid):
    data = {
        "model": model,
        "litellm_call_id": cid,
        "messages": [{"role": "user", "content": cid}],
        "proxy_server_request": {"url": "http://litellm:4000/v1/chat/completions", "headers": {}},
    }
    await gw.h.async_pre_call_hook(SimpleNamespace(metadata={"kc_user": "priya"}, api_key="hk"), None, data, "x")
    await gw.router._core.__dict__["_core_async_get_available_deployment"](
        model, request_kwargs={"litellm_call_id": cid}
    )
    held = await gw.r.hgetall(keys.account_reservations(account_id="C"))
    resp = {"id": f"r-{cid}", "choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 9000}}
    await gw.h.async_log_success_event({"litellm_call_id": cid, "response_cost": 0.0}, resp, None, None)
    return float(held[cid].split("|")[2])


async def test_e236_each_request_counts_its_multiplier(gw):
    # 7.8 (E236): allowance 300, multipliers 0, 0.33, 1, 3 -> 0%, 0.11%, 0.333%, 1.0%
    held = [await settle(gw, f"github-copilot/{m}", f"req-{i}") for i, m in enumerate(MULTIPLIERS) if i < 4]
    assert [round(h, 3) for h in held] == [0.0, 0.11, 0.333, 1.0]  # reserved exactly, not the 0.5% default
    evs = [RequestEvent.from_fields(f) for _, f in await gw.r.xrange(REQUEST_STREAM)]
    assert [round(e.window_pct or 0.0, 3) for e in evs] == [0.0, 0.11, 0.333, 1.0]
    assert not any(e.window_estimate for e in evs)
    k = keys.attribution(account_id="C", window="month", reset_ms=str(await window_reset(gw)))
    assert round(float(await gw.r.hget(k, "own")), 3) == round(0.11 + 1 / 3 + 1.0, 3)


async def test_e2004_model_without_multiplier_counts_the_highest_as_estimate(gw, caplog):
    # 7.45 (E2004): no multiplier, highest in the definition 10 -> 10 requests (3.33%), estimate, one log line
    with caplog.at_level(logging.WARNING, "keyconnect"):
        held = await settle(gw, "github-copilot/gpt-5-new", "req-x")
    assert round(held, 2) == 3.33
    (ev,) = [RequestEvent.from_fields(f) for _, f in await gw.r.xrange(REQUEST_STREAM)]
    assert round(ev.window_pct or 0.0, 2) == 3.33 and ev.window_estimate
    lines = [r for r in caplog.records if "gpt-5-new" in r.getMessage()]
    assert len(lines) == 1


def test_multiplier_lookup():
    assert quota.request_multiplier("github-copilot/gpt-4.1", {"gpt-4.1": 1}) == (1, False)
    assert quota.request_multiplier("github-copilot/x", {"gpt-4.1": 1, "o1": 10}) == (10, True)
    assert quota.request_multiplier("github-copilot/x", {}) == (1.0, True)


async def window_reset(gw):
    return (await gw.r.hgetall(keys.window(account_id="C", window="month")))["reset_ms"]
