"""Desktop class `/api/app/*`: Keycloak bearer (`azp` = desktop client) + `X-KeyConnect-App`. Assembly: WP-websec."""

from fastapi import APIRouter

from ...errors import ERROR_RESPONSES
from . import accounts, events, session, sharing

router = APIRouter(tags=["app"], responses=ERROR_RESPONSES)
for module in (session, events, accounts, sharing):
    router.include_router(module.router)
