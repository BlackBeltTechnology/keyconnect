"""Account <-> LiteLLM deployment (D1, litellm-admin, spikes 2.3, 2.5, 2.10, 2.13).

One wildcard deployment per account: `model_name = <modelPrefix>/*`, `litellm_params.model` from the
definition. The credential goes only in `litellm_params.api_key` (never `extra_headers`, 2.13). ChatGPT
carries `custom_llm_provider: chatgpt` (2.10); Copilot is an `openai/` deployment with the Copilot headers
and the exchange's `api_base`. A refresh writes only `api_key` and `kc_token_expires` in one
`/model/update` (G33); `kc_*` fields change only with account state. The definition's `modelInfo` capability flags
(`supports_reasoning`) go into `model_info` at create.
"""

from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..litellm_admin.client import LiteLLM
from .definitions import PRICE_PARAMS, Definition


def deployment_id(account_id: str) -> str:
    return f"kc-acct-{account_id}"


def model_info(
    *,
    dep_id: str,
    account_id: str,
    owner: str | None,
    group: str | None,
    plan: str,
    status: str,
    models: list[str],
    token_expires_ms: int | None,
    paused_by: str | None = None,
    label: str | None = None,
    shared_all: bool = False,
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "id": dep_id,
        "kc_account": account_id,
        "kc_owner": owner or "",
        "kc_group": group or "",
        "kc_plan": plan,
        "kc_token_expires": token_expires_ms or 0,
        "kc_status": status,
        "kc_models": sorted(models),
    }
    if paused_by == "keyconnect":
        info["kc_paused_by"] = "keyconnect"
    if shared_all:
        info["kc_shared_all"] = True  # a provider shared with all groups (D18): no owner, no group
    elif owner is None:
        info["kc_managed"] = True  # a group account (D24), kept alive by the group's admins
    if label is not None:
        info["kc_label"] = label  # the owner's account name, for admins in the LiteLLM UI
    return info


def litellm_params(
    d: Definition, api_key: str, api_base: str | None = None, extra: dict[str, str] | None = None
) -> dict[str, Any]:
    """`extra`: the connect form's other LiteLLM params (AWS keys, Vertex credentials, api_version, api_base); its
    prices ($ per 1M tokens) become LiteLLM's custom price per token."""
    params: dict[str, Any] = {"model": d.deployment.litellm_model}
    if api_key:
        params["api_key"] = api_key
    if d.deployment.custom_llm_provider:
        params["custom_llm_provider"] = d.deployment.custom_llm_provider
    params.update({k: v for k, v in (extra or {}).items() if k not in ("model", "api_key", *PRICE_PARAMS)})
    params.update({p: float(Decimal(extra[f]) / 1_000_000) for f, p in PRICE_PARAMS.items() if extra and f in extra})
    base = api_base or params.get("api_base") or d.deployment.api_base
    if base:
        params["api_base"] = base
    if d.deployment.extra_headers:
        params["extra_headers"] = dict(d.deployment.extra_headers)
    return params


def new_body(
    d: Definition,
    api_key: str,
    info: dict[str, Any],
    api_base: str | None = None,
    extra: dict[str, str] | None = None,
    route: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """`route`: the route settings' params (`route_settings.deployment_params`: timeouts, `extra_headers`)."""
    params = {**litellm_params(d, api_key, api_base, extra), **(route or {})}
    model_info = {**d.deployment.model_info, **info}
    urls = sorted(k for k, v in (extra or {}).items() if str(v).startswith(("http://", "https://")))
    if urls:
        model_info["kc_user_urls"] = urls  # endpoints the user entered: the strategy re-checks them before each request
    return {"model_name": f"{d.deployment.model_prefix}/*", "litellm_params": params, "model_info": model_info}


def token_body(dep_id: str, api_key: str, token_expires_ms: int | None) -> dict[str, Any]:
    return {
        "model_info": {"id": dep_id, "kc_token_expires": token_expires_ms or 0},
        "litellm_params": {"api_key": api_key},
    }


def state_body(dep_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    return {"model_info": {"id": dep_id, **fields}, "litellm_params": {}}


def params_body(dep_id: str, params: dict[str, Any]) -> dict[str, Any]:
    """Route settings into a live deployment; `/model/update` merges, so `extra_headers` goes whole."""
    return {"model_info": {"id": dep_id}, "litellm_params": params}


async def create(session: AsyncSession, ll: LiteLLM, dep_id: str, body: dict[str, Any]) -> None:
    await ll.write(session, "deployment", dep_id, "new", "/model/new", body)


async def update(session: AsyncSession, ll: LiteLLM, dep_id: str, body: dict[str, Any]) -> None:
    await ll.write(session, "deployment", dep_id, "update", "/model/update", body)


async def delete(session: AsyncSession, ll: LiteLLM, dep_id: str) -> None:
    await ll.write(session, "deployment", dep_id, "delete", "/model/delete", {"id": dep_id})
