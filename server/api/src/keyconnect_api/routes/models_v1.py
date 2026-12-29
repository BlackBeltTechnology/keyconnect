"""Model class routes served by keyconnect-api, and the served LiteLLM cost map (gateway-runtime). WP-gateway.

`GET /v1/models` and `/v1/models/{id}` list provider-prefixed ids the caller's group can reach (OpenAI
list shape; Anthropic shape when `anthropic-version` is sent). `{id}` may hold `/` or `%2F`. A bare id maps
to its prefixed id when exactly one family has it, else 404 `keyconnect_model_ambiguous` with candidates.
`/internal/model-cost-map.json` is `LITELLM_MODEL_COST_MAP_URL` (internal only), with `kc_map_version`.

Reachable = the allow-lists of the group's usable accounts (status active or refresh_failing) that the
caller owns, that share spare room, or that carry a live gift to the caller, plus those of providers shared with all
groups whose cap for the group is above 0 (redis-kc mirror).
"""

import os
import time
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from keyconnect_plugin import aliases
from keyconnect_plugin.ledger import keys
from pydantic import BaseModel

from ..catalog import runtime, served
from ..catalog.conformance_families import FAMILIES, chat_families_async, family_for
from ..errors import ERROR_RESPONSES, Code, KeyConnectError, unavailable
from ..keyauth import ApiKeyUser, redis_kc

router = APIRouter(tags=["models"], responses=ERROR_RESPONSES)
USABLE = frozenset({"active", "refresh_failing"})
INPUT_FLAGS = (("image", "supports_vision"), ("pdf", "supports_pdf_input"), ("audio", "supports_audio_input"))


class Model(BaseModel):
    id: str  # provider-prefixed, e.g. anthropic/claude-sonnet-4-5
    object: Literal["model"] = "model"
    created: int
    owned_by: str  # provider family
    context_window: int | None  # None = unknown
    max_output_tokens: int | None
    input_cost_per_mtok: float | None
    output_cost_per_mtok: float | None
    reasoning: bool
    input_types: list[str]  # text, image, pdf, audio
    cache_read_cost_per_mtok: float | None
    cache_write_cost_per_mtok: float | None
    family: str | None  # conformance family key (claude, kimi, ...); None = not a conformance family
    recommended_api: Literal["responses", "chat_completions"]


class ModelList(BaseModel):
    object: Literal["list"] = "list"
    data: list[Model]


async def reachable(user_id: str, group_id: str) -> set[str]:
    r = redis_kc()
    ids = sorted(await r.smembers(keys.group_accounts(group_id=group_id)))  # type: ignore[misc]
    p = r.pipeline(transaction=False)
    for a in ids:
        p.hgetall(keys.account(account_id=a))
        p.smembers(keys.account_models(account_id=a))
        p.smembers(keys.account_gifts(account_id=a))
        p.hget(keys.shared_caps(account_id=a), group_id)
    res = await p.execute()
    now_ms = int(time.time() * 1000)
    out: set[str] = set()
    gift_owner: dict[str, set[str]] = {}
    for i, _ in enumerate(ids):
        head, models, gifts, cap = res[i * 4 : i * 4 + 4]
        if head.get("status", "active") not in USABLE:
            continue
        if head.get("shared_all") == "1":  # D18: no group of its own, served within the group's cap (as routing)
            if float(cap or 0) > 0:
                out |= models
        elif head.get("group") != group_id:
            continue
        elif head.get("owner") == user_id or head.get("sharing") == "1":
            out |= models
        elif gifts:
            for g in gifts:
                gift_owner.setdefault(g, set()).update(models)
    if gift_owner:
        p = r.pipeline(transaction=False)
        for g in gift_owner:
            p.hgetall(keys.gift(gift_id=g))
        for g, gh in zip(gift_owner, await p.execute(), strict=True):
            ends = int(float(gh.get("ends_ms") or 0))
            if gh.get("receiver") == user_id and gh.get("status") == "active" and (ends == 0 or ends > now_ms):
                out |= gift_owner[g]
    return out


def _per_mtok(v: Any) -> float | None:
    return round(float(v) * 1_000_000, 6) if v is not None else None


def describe(model_id: str, chat_families: frozenset[str] = frozenset()) -> Model:
    e = served.lookup(model_id) or {}
    family = family_for(model_id)
    inputs = ["text"] + [kind for kind, flag in INPUT_FLAGS if e.get(flag)]
    return Model(
        id=model_id,
        created=0,
        owned_by=model_id.split("/", 1)[0],
        context_window=e.get("max_input_tokens"),
        max_output_tokens=e.get("max_output_tokens"),
        input_cost_per_mtok=_per_mtok(e.get("input_cost_per_token")),
        output_cost_per_mtok=_per_mtok(e.get("output_cost_per_token")),
        reasoning=bool(e.get("supports_reasoning")),
        input_types=inputs,
        cache_read_cost_per_mtok=_per_mtok(e.get("cache_read_input_token_cost")),
        cache_write_cost_per_mtok=_per_mtok(e.get("cache_creation_input_token_cost")),
        family=family,
        recommended_api="chat_completions" if family and FAMILIES[family].name in chat_families else "responses",
    )


def _anthropic(m: Model) -> dict[str, Any]:
    return {"type": "model", "display_name": m.id, "created_at": "1970-01-01T00:00:00Z", **m.model_dump()}


@router.get("/v1/models", response_model=ModelList)
async def list_models(request: Request, who: ApiKeyUser) -> Any:
    listed = await chat_families_async()
    models = [describe(m, listed) for m in sorted(await reachable(who.user_id, who.require_group()))]
    if "anthropic-version" in request.headers:
        return JSONResponse(
            {
                "data": [_anthropic(m) for m in models],
                "has_more": False,
                "first_id": models[0].id if models else None,
                "last_id": models[-1].id if models else None,
            }
        )
    return ModelList(data=models)


@router.get("/v1/models/{model_id:path}", response_model=Model)
async def get_model(request: Request, model_id: str, who: ApiKeyUser) -> Any:
    mine = await reachable(who.user_id, who.require_group())
    found = aliases.resolve(model_id, mine)
    if isinstance(found, list) and len(found) > 1:
        raise KeyConnectError(
            404, Code.MODEL_AMBIGUOUS, f"Several providers have {model_id}; use one of: {', '.join(found)}"
        )
    if isinstance(found, list) or found not in mine:
        raise KeyConnectError(404, Code.MODEL_NOT_AVAILABLE, f"No account in your group serves {model_id}")
    m = describe(found, await chat_families_async())
    return JSONResponse(_anthropic(m)) if "anthropic-version" in request.headers else m


@router.get("/internal/model-cost-map.json", response_model=dict[str, Any])
async def model_cost_map() -> Response:
    """`LITELLM_MODEL_COST_MAP_URL`: the live served map (with `kc_map_version`); 503 before one exists."""
    if os.environ.get("KEYCONNECT_DATABASE_URL"):
        from ..identity import store

        await runtime.sync_live(store.sessions())
    if not served.version():
        raise unavailable("No served model map yet")
    return Response(served.body(), media_type="application/json")
