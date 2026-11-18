"""Decrypted current credential of one account, for keyconnect-api code that calls a provider itself
(WP-gateway's count_tokens forwarding). Frozen signature (docs/architecture.md section 3).

Never refreshes: an account that is not active, has no stored key or whose access token has expired gets
None (the caller picks another account). Copilot also gets None: its short-lived token lives only in the
LiteLLM deployment, KeyConnect stores just the GitHub token (6.31).
"""

import uuid
from dataclasses import dataclass, field

from ..db.models import Account, AccountCredential
from . import definitions
from .service import Deps


@dataclass(frozen=True)
class Credential:
    api_base: str | None
    headers: dict[str, str] = field(default_factory=dict)
    api_key: str = field(default="", repr=False)
    custom_llm_provider: str | None = None


async def credential_for(account_id: uuid.UUID, deps: Deps | None = None) -> Credential | None:
    if deps is None:
        from . import service

        deps = service.get()
    async with deps.sessions() as session:
        a = await session.get(Account, account_id)
        cred = await session.get(AccountCredential, account_id)
        if a is None or cred is None or a.status != "active":
            return None
        if cred.access_expires_at is not None and cred.access_expires_at.timestamp() <= deps.now():
            return None
        d = await definitions.active(session, a.provider_id)
    if d is None:
        return None
    secret = deps.ring.open_json(cred.ciphertext, cred.key_id)
    key = secret.get("access") or secret.get("api_key")
    if not key:
        return None
    dep = d.deployment
    return Credential(dep.api_base, dict(dep.extra_headers), key, dep.custom_llm_provider)
