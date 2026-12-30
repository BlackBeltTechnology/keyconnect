"""`POST /v1/messages/count_tokens` (spike 2.8 decision): LiteLLM runs no hooks on it, so keyconnect-api
validates the key, picks an account of the caller's own group with the routing rules and forwards the
body unchanged to the provider; no reservation, no quota cost. Anthropic error shape. WP-gateway.

Routing is `routing.decide` on a read-only `state.load` snapshot (the conversation's pin is honoured but
never written or dropped). Only `anthropic/*` models: a bare id means `anthropic/<id>`. An account without a
usable credential (`credentials.credential_for` is None: not active, expired token, Copilot) is skipped and
the rules pick again; none left = 503. The provider's answer (count or error) is passed through. The call goes
through the outbound guard (`outbound.fetch`, security review 14.2 M4 follow-up): https, the credential's
`api_base` host only, public addresses only (pinned, SNI kept), no redirects, 1 MB; refused or failed = 503.
"""

import time
import uuid
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, Response
from keyconnect_plugin import convkey, routing, state
from keyconnect_plugin.ledger import keys
from keyconnect_plugin.ledger.client import LedgerUnavailable
from pydantic import BaseModel

from .. import outbound
from ..accounts import credentials
from ..errors import ERROR_RESPONSES, Code, KeyConnectError, unavailable
from ..keyauth import ApiKeyUser, redis_kc

router = APIRouter(tags=["models"], responses=ERROR_RESPONSES)
ANTHROPIC = "anthropic/"
DEFAULT_BASE = "https://api.anthropic.com"
OAUTH_PREFIX, OAUTH_BETA = "sk-ant-oat", "oauth-2025-04-20"
TIMEOUT_S = 30.0
MAX_BYTES = 1_000_000
transport: httpx.AsyncBaseTransport | None = None  # test seams
resolver: outbound.Resolver = outbound.system_resolve


class TokenCount(BaseModel):
    input_tokens: int


def _model(body: dict[str, Any]) -> str:
    m = body.get("model")
    if not isinstance(m, str) or not m:
        raise KeyConnectError(400, Code.BAD_REQUEST, "model is required")
    return m if "/" in m else ANTHROPIC + m


async def _choose(who: Any, body: dict[str, Any], model: str) -> tuple[str, credentials.Credential]:
    r = redis_kc()
    gid = who.require_group()
    now = int(time.time() * 1000)
    try:
        ids = sorted(await r.smembers(keys.group_accounts(group_id=gid)))  # type: ignore[misc]
        p = r.pipeline(transaction=False)
        for aid in ids:
            p.hget(keys.account(account_id=aid), "deployment_id")
        deployments = {d for d in await p.execute() if d}
        caller = state.Caller(who.user_id, gid, "one")
        conv = convkey.conv_hash(body, who.key_hash or "")
        snap = await state.load(r, caller, model, deployments, who.key_hash or "", conv, now)
    except (LedgerUnavailable, *state.REDIS_ERRORS) as e:
        raise unavailable("KeyConnect routing is unavailable") from e
    excluded: set[str] = set()
    while True:
        d = routing.decide(snap, model, deployments, now, excluded=frozenset(excluded))
        if d.choice is None:
            if excluded:
                raise unavailable("No account of your group can count tokens right now")
            rf = d.refusal
            assert rf is not None
            headers = {"Retry-After": str(rf.retry_after_s)} if rf.retry_after_s else None
            raise KeyConnectError(rf.status, Code(rf.code), rf.message, headers)
        a = d.choice.account
        cred = await credentials.credential_for(uuid.UUID(a.account_id))
        if cred is not None:
            return a.account_id, cred
        excluded.add(a.deployment_id)


def _headers(request: Request, cred: credentials.Credential) -> dict[str, str]:
    betas = [b.strip() for b in request.headers.get("anthropic-beta", "").split(",") if b.strip()]
    h = {
        "content-type": "application/json",
        "anthropic-version": request.headers.get("anthropic-version", "2023-06-01"),
    }
    h.update(cred.headers)
    if cred.api_key.startswith(OAUTH_PREFIX):
        h["authorization"] = f"Bearer {cred.api_key}"
        betas += [] if OAUTH_BETA in betas else [OAUTH_BETA]
    else:
        h["x-api-key"] = cred.api_key
    if betas:
        h["anthropic-beta"] = ",".join(betas)
    return h


@router.post("/v1/messages/count_tokens", response_model=TokenCount)
async def count_tokens(request: Request, body: Annotated[dict[str, Any], Body()], who: ApiKeyUser) -> Response:
    model = _model(body)
    if not model.startswith(ANTHROPIC):
        raise KeyConnectError(404, Code.MODEL_NOT_AVAILABLE, f"Token counting is not available for {model}")
    # the same conversation as the request that follows
    seen = {**body, "proxy_server_request": {"headers": dict(request.headers)}}
    _, cred = await _choose(who, seen, model)
    url = (cred.api_base or DEFAULT_BASE).rstrip("/") + "/v1/messages/count_tokens"
    policy = outbound.Policy(frozenset({httpx.URL(url).host}), MAX_BYTES, TIMEOUT_S)
    try:
        resp = await outbound.fetch(
            url,
            policy,
            method="POST",
            json={**body, "model": model[len(ANTHROPIC) :]},
            headers=_headers(request, cred),
            resolver=resolver,
            transport=transport,
        )
    except (outbound.OutboundRefused, outbound.OutboundFailed) as e:
        raise unavailable("The provider did not answer") from e
    try:
        return JSONResponse(resp.json(), status_code=resp.status_code)
    except ValueError:
        return Response(resp.content, status_code=resp.status_code, media_type=resp.headers.get("content-type"))
