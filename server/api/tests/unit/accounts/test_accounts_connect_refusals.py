"""L1: refusals at connect (subscription-accounts "Credential checked before an account is created", "Supported account
types"). Test-plan 13 (plan entry) and 15 (no credit). The error texts are what LiteLLM answers (recorded
on 1.109.1): its OpenAI client keeps the provider's message and drops the code (OpenAI, Z.ai)."""

import asyncio

import pytest
from keyconnect_api.accounts import connect_form, definitions, logins, quota
from keyconnect_api.db.models import Account
from keyconnect_api.errors import KeyConnectError
from sqlalchemy import func, select

QUOTA = "You exceeded your current quota, please check your plan and billing details."
NO_CREDIT = [
    # OpenAI's `insufficient_quota`: by its code, or by the sentence with OpenAI's own docs link
    "litellm.RateLimitError: RateLimitError: OpenAIException - insufficient_quota: " + QUOTA,
    "litellm.RateLimitError: RateLimitError: OpenAIException - " + QUOTA + " For more information on this error, "
    "read the docs: https://platform.openai.com/docs/guides/error-codes/api-errors.",
    # Z.ai 1113
    "litellm.RateLimitError: RateLimitError: ZaiException - Insufficient balance or no resource package. "
    "Please recharge.",
    'litellm.RateLimitError: RateLimitError: DeepseekException - {"error": {"code": "1113", "message": "x"}}',
    # 402
    'litellm.BadRequestError: DeepseekException - {"error": {"message": "Insufficient Balance"}}',
    "litellm.PaymentRequiredError: GeminiException - {}",
    "litellm.APIError: GroqException - Error code: 402 - no credit",
    # Anthropic's 400 and other 4xx
    "litellm.BadRequestError: AnthropicException - Your credit balance is too low to access the Anthropic API.",
    'litellm.APIError: APIError: OpenrouterException - {"error": {"message": "Insufficient credits"}}',
    "litellm.BadRequestError: XException - insufficient funds",
]
BUSY = [
    "litellm.RateLimitError: litellm.RateLimitError: GeminiException - " + QUOTA + " For more information on this "
    "error, head to: https://ai.google.dev/gemini-api/docs/rate-limits.",
    "litellm.RateLimitError: GroqException - Rate limit reached: Limit 6000, Used 402, Requested 16. Upgrade at "
    "https://console.groq.com/settings/billing",
    "litellm.ServiceUnavailableError: XException - insufficient funds lookup failed",
    "litellm.RateLimitError: GroqException - slow down\nstack trace: ... insufficient balance",
]


async def _count(deps) -> int:
    async with deps.sessions() as s:
        return await s.scalar(select(func.count()).select_from(Account))


def _openai(deps):
    return logins.connect_api_key(deps, "ben", "g-platform", "openai_api", {"api_key": "sk-secret"}, 20, None)


def _health(fake_litellm, err):
    fake_litellm.health = {"status": "error", "result": {"error": err}}


@pytest.fixture
def one_model():
    from keyconnect_api.catalog import served

    saved = dict(served._map)
    served.install({"openai/gpt-4o-mini": {"litellm_provider": "openai", "mode": "chat"}})
    yield
    served.install(saved)


@pytest.mark.parametrize("error", NO_CREDIT)
async def test_a_key_without_credit_is_told_so(deps, fake_litellm, one_model, error):
    _health(fake_litellm, error)
    with pytest.raises(KeyConnectError) as e:
        await _openai(deps)
    assert e.value.status == 400
    assert (
        e.value.message == "OpenAI API accepted the key but says it has no credit left. Add credit there and try again."
    )
    assert await _count(deps) == 0 and not fake_litellm.deployments


@pytest.mark.parametrize("error", BUSY)
async def test_a_busy_provider_that_speaks_of_billing_connects(deps, fake_litellm, one_model, error):
    _health(fake_litellm, error)
    a = await _openai(deps)
    assert a.deployment_id in fake_litellm.deployments


async def test_missing_permissions_are_a_refused_key(deps, fake_litellm, one_model):
    _health(fake_litellm, "litellm.PermissionDeniedError: OpenAIException - insufficient permissions")
    with pytest.raises(KeyConnectError, match="doesn't look like a key for this provider"):
        await _openai(deps)


# ------------------------------------------------------------------ Z.ai GLM Coding Plan (design D3)
NO_PLAN = {"code": 500, "msg": "no coding plan", "success": False}


@pytest.fixture
def usage(monkeypatch):
    """The quota stream's reading of a key: `usage.body` is what Z.ai answered (None: no answer)."""

    class Usage:
        body: dict | None = None
        asked: list[str]

    async def read_usage(deps, definition, credential):
        Usage.asked.append(definition.id)
        return Usage.body

    Usage.asked = []
    monkeypatch.setattr(quota, "read_usage", read_usage, raising=False)
    monkeypatch.setattr(quota, "no_plan", lambda definition, body: body == NO_PLAN, raising=False)
    return Usage


def _plan(deps):
    return logins.connect_api_key(deps, "ben", "g-platform", "zai_glm", {"api_key": "zai-secret"}, None, None)


async def test_a_key_without_a_plan_is_pointed_to_zai_api(deps, fake_litellm, usage):
    usage.body = NO_PLAN
    with pytest.raises(KeyConnectError) as e:
        await _plan(deps)
    assert e.value.status == 400
    assert e.value.message == "This key has no GLM Coding Plan. Connect it as Z.ai API instead."
    assert await _count(deps) == 0 and not fake_litellm.deployments and usage.asked == ["zai_glm"]


@pytest.mark.parametrize("body", [{"code": 200, "data": {}}, {"code": 401, "msg": "token expired"}, None])
async def test_any_other_usage_answer_leaves_it_to_the_key_check(deps, fake_litellm, usage, body):
    usage.body = body
    a = await _plan(deps)
    assert a.deployment_id in fake_litellm.deployments


async def test_a_slow_usage_endpoint_does_not_hold_up_the_connect(deps, fake_litellm, usage, monkeypatch):
    async def slow(deps, definition, credential):
        await asyncio.sleep(5)

    monkeypatch.setattr(quota, "read_usage", slow)
    monkeypatch.setattr(logins, "PLAN_CHECK_S", 0.01)
    a = await asyncio.wait_for(_plan(deps), 3)
    assert a.deployment_id in fake_litellm.deployments


async def test_a_mistyped_key_keeps_its_message(deps, fake_litellm, usage):
    from keyconnect_api.catalog import served

    saved = dict(served._map)
    served.install({"zai/glm-4.6": {"litellm_provider": "zai", "mode": "chat"}})
    try:
        usage.body = {"code": 401, "msg": "token expired"}
        _health(fake_litellm, "litellm.AuthenticationError: AnthropicException - 401")
        with pytest.raises(KeyConnectError, match="doesn't look like a key for this provider"):
            await _plan(deps)
    finally:
        served.install(saved)


async def test_other_providers_are_not_asked_for_a_plan(deps, fake_litellm, usage):
    usage.body = NO_PLAN
    await _openai(deps)
    assert usage.asked == []


@pytest.mark.parametrize("key", ["gsk_abc\u200b", "gsk_abc\u00e9", "gsk_a\tbc"])
async def test_a_key_no_header_can_carry_is_refused(key):
    d = definitions.shipped()["zai_glm"]
    with pytest.raises(connect_form.FormError, match="doesn't look like a key"):
        await connect_form.check(d, {"api_key": key}, [], None)
