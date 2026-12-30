"""One cheap call to check a pasted credential (subscription-accounts "Every LiteLLM provider is connectable").

LiteLLM's own `/health/test_connection` runs one completion (`max_tokens` 16) with the account's params on the
cheapest model the account will allow (catalog, the endpoint's `/models` or the SageMaker endpoint); LiteLLM signs
AWS / Vertex / Azure requests itself. An account with no model is not probed. An authentication, permission, bad
request or unreachable-endpoint answer refuses the account; a rate limit, timeout or provider 5xx (and a gateway
that can't run the test) lets it connect: the provider is busy, not the credential wrong. The answer text is
never logged (it may echo the request). Without a verdict an entered `api_base` must at least answer (`NoAnswer`).
"""

import logging
import re

import httpx

from ..catalog import served
from ..litellm_admin.client import LiteLLMError
from . import allowlist, deployments
from .definitions import PRICE_PARAMS, Definition
from .service import Deps

log = logging.getLogger("keyconnect.accounts")
MAX_TOKENS = 16
TIMEOUT_S = 60.0
TRANSIENT = re.compile(
    r"RateLimit|Timeout|ServiceUnavailable|InternalServerError|BadGateway|\b(429|500|502|503|504|529)\b", re.I
)


class Rejected(Exception):
    pass


class NoAnswer(Exception):
    """Nothing listens at the entered address."""


def _price(model_id: str) -> float:
    row = served.lookup(model_id) or {}
    v = row.get("input_cost_per_token")
    return float(v) if isinstance(v, int | float) else float("inf")


def probe_model(d: Definition, models: list[str]) -> str | None:
    """The LiteLLM model the check calls: the cheapest allowed model (None: no check)."""
    if not models:
        return None
    bare = min(models, key=lambda i: (_price(i), i)).split("/", 1)[1]
    return d.deployment.litellm_model.replace("*", bare)


async def check(deps: Deps, d: Definition, api_key: str, extra: dict[str, str], models: list[str]) -> None:
    """Raises `Rejected` when the provider refused the credential, `NoAnswer` when nobody answers at `api_base`."""
    if not await _accepted(deps, d, api_key, extra, models):
        base = extra.get("api_base")
        if base and not await allowlist.answers(deps, base):
            raise NoAnswer(d.name)


async def _accepted(deps: Deps, d: Definition, api_key: str, extra: dict[str, str], models: list[str]) -> bool:
    """True: the call worked; False: no verdict."""
    model = probe_model(d, models)
    if model is None:
        log.info("credential check skipped for %s: no model", d.id)
        return False
    # without the price: outside a deployment LiteLLM would keep it for every account's model of this name
    extra = {k: v for k, v in extra.items() if k not in PRICE_PARAMS}
    params = {**deployments.litellm_params(d, api_key, None, extra), "model": model, "max_tokens": MAX_TOKENS}
    try:
        r = await deps.litellm.call(
            "POST", "/health/test_connection", {"litellm_params": params, "mode": "chat"}, timeout=TIMEOUT_S
        )
    except (LiteLLMError, httpx.HTTPError) as e:
        log.warning("credential check for %s could not run (%s); connecting unchecked", d.id, type(e).__name__)
        return False
    if not isinstance(r, dict) or r.get("status") != "error":
        return True
    result = r.get("result")
    err = str((result or {}).get("error") if isinstance(result, dict) else result)
    if TRANSIENT.search(err):
        log.warning("credential check for %s: provider busy; connecting unchecked", d.id)
        return False
    log.info("credential check for %s refused", d.id)
    raise Rejected(d.name)
