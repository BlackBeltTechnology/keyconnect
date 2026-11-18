"""API-key callers of keyconnect-api's own `/v1` routes (`/v1/models*`, `/v1/messages/count_tokens`). WP-gateway."""

from typing import Annotated

from fastapi import Depends, Request

from .auth import Principal
from .errors import not_implemented


async def api_key_principal(request: Request) -> Principal:
    """API key from `Authorization: Bearer` or `x-api-key`, checked with LiteLLM `/key/info` (cached 15 s,
    busted over `Channel.KEY_CACHE`); user from the key's `kc_user`, group and role from the membership store."""
    raise not_implemented()


ApiKeyUser = Annotated[Principal, Depends(api_key_principal)]
