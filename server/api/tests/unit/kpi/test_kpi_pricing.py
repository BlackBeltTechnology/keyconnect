"""Cost KPIs at list price (9.15, E347) and unknown-model estimates (9.16, E348) at L1: the request cost comes from
LiteLLM's own cost function over the served map (the success hook's `response_cost`) or from the plugin's sibling
estimate, is stored as `cost_list_usd` / `cost_estimate`, and the Cost tab sums it."""

from datetime import UTC, datetime, timedelta

import litellm
import pytest
from keyconnect_plugin import hooks
from litellm.types.utils import PromptTokensDetailsWrapper, Usage

from .conftest import NOW, add_rows, ev

T = datetime.fromtimestamp(NOW, UTC)


@pytest.fixture
def served(monkeypatch):
    m = {
        "claude-listed": {
            "litellm_provider": "anthropic",
            "mode": "chat",
            "input_cost_per_token": 3e-6,
            "output_cost_per_token": 15e-6,
            "cache_read_input_token_cost": 0.3e-6,
        },
        "claude-mid": {"litellm_provider": "anthropic", "mode": "chat", "input_cost_per_token": 15e-6},
        "claude-free": {"litellm_provider": "anthropic", "mode": "chat", "input_cost_per_token": 0.0},
        "gpt-big": {"litellm_provider": "openai", "mode": "chat", "input_cost_per_token": 60e-6},
    }
    monkeypatch.setattr(litellm, "model_cost", m)
    return m


async def cost_tab(api) -> dict:
    r = await api.get("/api/web/kpi/cost")
    assert r.status_code == 200, r.text
    return r.json()


async def test_e347_cost_kpi_at_list_price(api, sessions, served):
    # 1M input, 200k output, 500k cache read via a subscription: 3 + 3 + 0.15 = $6.15 (list price, not the fee)
    usage = Usage(
        prompt_tokens=1_500_000,  # LiteLLM counts cached tokens inside the prompt
        completion_tokens=200_000,
        total_tokens=1_700_000,
        prompt_tokens_details=PromptTokensDetailsWrapper(cached_tokens=500_000),
        cache_read_input_tokens=500_000,
    )
    p_in, p_out = litellm.cost_per_token(model="claude-listed", custom_llm_provider="anthropic", usage_object=usage)
    assert p_in + p_out == pytest.approx(6.15)
    row = ev(ts=T - timedelta(minutes=5), model="anthropic/claude-listed", provider_family="anthropic")
    row.update(cost_list_usd=p_in + p_out, input_tokens=1_000_000, output_tokens=200_000, cache_read_tokens=500_000)
    await add_rows(sessions, [row])
    body = await cost_tab(api)
    assert body["cost_usd"] == pytest.approx(6.15)
    assert body["models"][0]["estimate"] is False


async def test_e348_unknown_model_price_is_an_estimate(api, sessions, served):
    # unpriced Anthropic model; siblings $3, $15, $0 per 1M input; OpenAI $60: 1M input -> $15.00, estimate
    usage = {"input": 1_000_000, "output": 0, "cache_read": 0}
    guess = hooks.estimate_cost("anthropic/claude-unpriced", usage)
    assert guess == pytest.approx(15.0)
    row = ev(ts=T - timedelta(minutes=5), model="anthropic/claude-unpriced", provider_family="anthropic")
    row.update(cost_list_usd=guess, cost_estimate=True, input_tokens=1_000_000, output_tokens=0)
    await add_rows(sessions, [row])
    body = await cost_tab(api)
    assert body["cost_usd"] == pytest.approx(15.0)
    assert body["models"][0]["estimate"] is True
