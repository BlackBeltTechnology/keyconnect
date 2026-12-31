"""Check of a pasted credential before the account is created (subscription-accounts "Credential checked before an
account is created").

LiteLLM's own `/health/test_connection` runs one completion (`max_tokens` 16) with the account's params on the
cheapest chat model the account will allow (catalog, the endpoint's `/models` or the SageMaker endpoint); LiteLLM signs
AWS / Vertex / Azure requests itself. An account with no model is not probed. An authentication error or missing credit
refuses the account at once. Any other refusal may be about the model (not in the plan, no chat model): up to `TRIES`
models over the price range are asked, in `TIMEOUT_S` together, before the account is refused. A rate limit, timeout or
provider 5xx as the first answer (and a gateway that can't run the test) lets it connect: the provider is busy, not the
credential wrong. A key without
credit (`no_credit`) is decided before that and refused at once (`NoCredit`). The answer text is never logged (it may
echo the request). Without a verdict an entered `api_base`
must at least answer (`NoAnswer`).
"""

import logging
import re
import time
import uuid

import httpx

from ..catalog import served
from ..litellm_admin.client import LiteLLMError
from . import allowlist, deployments
from .definitions import PRICE_PARAMS, Definition
from .service import Deps

log = logging.getLogger("keyconnect.accounts")
MAX_TOKENS = 16
TRIES = 4
TIMEOUT_S = 60.0
TRANSIENT = re.compile(
    r"RateLimit|Timeout|ServiceUnavailable|InternalServerError|BadGateway|\b(429|500|502|503|504|529)\b", re.I
)

NOT_THE_MODEL = re.compile(r"AuthenticationError|\b401\b")  # the key: no other model helps

# An empty balance. LiteLLM's answer is text, and for OpenAI and Z.ai it keeps the provider's message without its code,
# so their two sentences are matched as well. A plain 429 that speaks of quota or billing (Google, Groq) is only busy.
PAYMENT_REQUIRED = re.compile(r"PaymentRequired|Error code: 402|['\"](?:code|status)['\"]: ?402\b")
RATE_LIMIT = re.compile(r"RateLimit|\b429\b")
EMPTY_BALANCE_429 = re.compile(
    r"insufficient_quota|['\"]code['\"]: ?['\"]?1113\b|insufficient balance or no resource package"
    r"|exceeded your current quota.*platform\.openai\.com",
    re.I,
)
SERVER_SIDE = re.compile(r"Timeout|ServiceUnavailable|InternalServerError|BadGateway", re.I)
EMPTY_BALANCE = re.compile(r"credit balance is too low|insufficient (balance|funds|credits)", re.I)


class Rejected(Exception):
    pass


class NoCredit(Exception):
    """The provider accepted the key and has nothing left to bill."""


class NoAnswer(Exception):
    """Nothing listens at the entered address."""


def _price(model_id: str) -> float:
    row = served.lookup(model_id) or {}
    v = row.get("input_cost_per_token")
    return float(v) if isinstance(v, int | float) else float("inf")


def _can_chat(model_id: str) -> bool:
    return (served.lookup(model_id) or {}).get("mode") in (None, "chat", "responses")  # None: an own server's model


def no_credit(error: str) -> bool:
    text = error.split("\nstack trace:")[0]
    if PAYMENT_REQUIRED.search(text):
        return True
    if RATE_LIMIT.search(text):
        return bool(EMPTY_BALANCE_429.search(text))
    return not SERVER_SIDE.search(text) and bool(EMPTY_BALANCE.search(text))


def probe_models(d: Definition, models: list[str]) -> list[str]:
    """The LiteLLM models the check may call: the cheapest allowed chat model, then others up to the dearest."""
    ranked = sorted([m for m in models if _can_chat(m)] or models, key=lambda i: (_price(i), i))
    last = len(ranked) - 1
    picks = dict.fromkeys(n * last // (TRIES - 1) for n in range(TRIES)) if ranked else {}
    return [d.deployment.litellm_model.replace("*", ranked[n].split("/", 1)[1]) for n in picks]


async def check(deps: Deps, d: Definition, api_key: str, extra: dict[str, str], models: list[str]) -> None:
    """Raises `Rejected` when the provider refused the credential, `NoCredit` when it has no credit left, `NoAnswer`
    when nobody answers at `api_base`."""
    if not await _accepted(deps, d, api_key, extra, models):
        base = extra.get("api_base")
        if base and not await allowlist.answers(deps, base):
            raise NoAnswer(d.name)


async def _accepted(deps: Deps, d: Definition, api_key: str, extra: dict[str, str], models: list[str]) -> bool:
    """True: the call worked; False: no verdict."""
    probes = probe_models(d, models)
    if not probes:
        log.info("credential check skipped for %s: no model", d.id)
        return False
    # without the price: outside a deployment LiteLLM would keep it for every account's model of this name
    extra = {k: v for k, v in extra.items() if k not in PRICE_PARAMS}
    params = {**deployments.litellm_params(d, api_key, None, extra), "max_tokens": MAX_TOKENS}
    deadline = time.monotonic() + TIMEOUT_S
    refused = False  # once refused, a busy answer no longer means the key is fine
    for model in probes:
        left = deadline - time.monotonic()
        if left < 1:
            break
        # some providers refuse a request without a conversation
        probe = {**params, "model": model, "litellm_session_id": str(uuid.uuid4())}
        try:
            r = await deps.litellm.call(
                "POST", "/health/test_connection", {"litellm_params": probe, "mode": "chat"}, timeout=left
            )
        except (LiteLLMError, httpx.HTTPError) as e:
            if refused:
                continue
            log.warning("credential check for %s could not run (%s); connecting unchecked", d.id, type(e).__name__)
            return False
        if not isinstance(r, dict) or r.get("status") != "error":
            return True
        result = r.get("result")
        err = str((result or {}).get("error") if isinstance(result, dict) else result)
        if no_credit(err):
            raise NoCredit(d.name)
        if TRANSIENT.search(err) and refused:
            continue
        if TRANSIENT.search(err):
            log.warning("credential check for %s: provider busy; connecting unchecked", d.id)
            return False
        log.info("credential check for %s refused on %s", d.id, model)
        refused = True
        if NOT_THE_MODEL.search(err):
            break
    raise Rejected(d.name)
