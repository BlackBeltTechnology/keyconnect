"""Model class routes served by keyconnect-api, and the served LiteLLM cost map (gateway-runtime). WP-gateway.

`GET /v1/models` and `/v1/models/{id}` list provider-prefixed ids the caller's group can reach (OpenAI
list shape; Anthropic shape when `anthropic-version` is sent). `{id}` may hold `/` or `%2F`. A bare id maps
to its prefixed id when exactly one family has it, else 404 `keyconnect_model_ambiguous` with candidates.
`/internal/model-cost-map.json` is `LITELLM_MODEL_COST_MAP_URL` (internal only), with `kc_map_version`.
"""

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel

from ..errors import ERROR_RESPONSES, not_implemented
from ..keyauth import ApiKeyUser

router = APIRouter(tags=["models"], responses=ERROR_RESPONSES)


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


class ModelList(BaseModel):
    object: Literal["list"] = "list"
    data: list[Model]


@router.get("/v1/models")
def list_models(who: ApiKeyUser) -> ModelList:
    raise not_implemented()


@router.get("/v1/models/{model_id:path}")
def get_model(model_id: str, who: ApiKeyUser) -> Model:
    raise not_implemented()


@router.get("/internal/model-cost-map.json")
def model_cost_map() -> dict[str, Any]:
    raise not_implemented()
