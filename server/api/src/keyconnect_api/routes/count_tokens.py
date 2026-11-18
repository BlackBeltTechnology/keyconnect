"""`POST /v1/messages/count_tokens` (spike 2.8 decision): LiteLLM runs no hooks on it, so keyconnect-api
validates the key, picks an account of the caller's own group with the routing rules and forwards the
body unchanged to the provider; no reservation, no quota cost. Anthropic error shape. WP-gateway.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body
from pydantic import BaseModel

from ..errors import ERROR_RESPONSES, not_implemented
from ..keyauth import ApiKeyUser

router = APIRouter(tags=["models"], responses=ERROR_RESPONSES)


class TokenCount(BaseModel):
    input_tokens: int


@router.post("/v1/messages/count_tokens")
def count_tokens(body: Annotated[dict[str, Any], Body()], who: ApiKeyUser) -> TokenCount:
    raise not_implemented()
