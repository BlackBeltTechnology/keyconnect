"""Browser class `/api/web/*` (BFF): `__Host-` session cookie + CSRF on state changes. Assembly: WP-websec."""

from fastapi import APIRouter

from ...errors import ERROR_RESPONSES
from . import accounts, group, invites, keys, me

router = APIRouter(tags=["web"], responses=ERROR_RESPONSES)
for module in (me, keys, accounts, group, invites):
    router.include_router(module.router)
