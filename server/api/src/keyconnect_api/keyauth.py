"""API-key callers of keyconnect-api's own `/v1` routes (`/v1/models*`, `/v1/messages/count_tokens`). WP-gateway.

The key is checked with LiteLLM `/key/info` (never a custom key check, identity spec), cached 15 s per key
hash and busted at once by a `Channel.KEY_CACHE` message (revoke, group move) on every replica. Owner =
the key's `kc_user` metadata; group and role come from the redis-kc membership mirror on every call.

Rate limits (security review 14.2 M5): every call counts per client IP (`keyip`) and, once resolved, per key
(`key`); an unknown key is remembered 15 s (no LiteLLM lookup) and failed lookups count per client IP
(`keyfail`), checked before the lookup. The principal is memoised on the request, so `RequestGuard`
authenticating before the body and the route dependency count one call.
"""

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, cast

import redis.asyncio as aioredis
from fastapi import Depends, Request
from keyconnect_plugin import state
from keyconnect_plugin.events import Channel
from keyconnect_plugin.ledger import client as ledger_client
from keyconnect_plugin.ledger import keys

from .auth import GroupState, Principal
from .errors import Code, KeyConnectError
from .litellm_admin.client import LiteLLM, key_hash
from .security import ratelimit

log = logging.getLogger("keyconnect.keyauth")
CACHE_S = 15.0
NEG_MAX = 10_000  # remembered unknown keys per replica (random keys must not grow memory without bound)
MEMO = "kc_api_key_principal"
_state: dict[str, Any] = {"ll": None, "redis": None, "clock": time.monotonic}
_cache: dict[str, tuple[float, dict[str, Any]]] = {}  # key hash -> (fetched at, /key/info)
_neg: dict[str, float] = {}  # unknown key hash -> looked up at


def configure(ll: LiteLLM | None, r: aioredis.Redis | None) -> None:
    """Tests: install the LiteLLM client and redis-kc connection (None = build from settings)."""
    _state["ll"], _state["redis"] = ll, r


def set_clock(clock: Callable[[], float] | None) -> None:
    _state["clock"] = clock or time.monotonic


def clear_cache() -> None:
    _cache.clear()
    _neg.clear()


def _ll() -> LiteLLM:
    if _state["ll"] is None:
        from . import settings

        s = settings.load()
        _state["ll"] = LiteLLM(s.litellm_url, s.require("litellm_master_key"))
    return cast(LiteLLM, _state["ll"])


def redis_kc() -> aioredis.Redis:
    if _state["redis"] is None:
        from . import settings

        _state["redis"] = ledger_client.connect(settings.load().redis_url)
    return cast(aioredis.Redis, _state["redis"])


def on_bust(raw: str | bytes) -> None:
    """A `Channel.KEY_CACHE` message: `{key_hash}` drops one entry, `{user_id}` every key of that user."""
    try:
        msg = json.loads(raw)
    except ValueError:
        return
    if h := msg.get("key_hash"):
        _cache.pop(h, None)
    if uid := msg.get("user_id"):
        for h, (_, info) in list(_cache.items()):
            if (info.get("metadata") or {}).get("kc_user") == uid:
                _cache.pop(h, None)


def _unauthenticated() -> KeyConnectError:
    return KeyConnectError(401, Code.UNAUTHENTICATED, "This API key is not valid")


def _secret(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth[:7].lower() == "bearer " and auth[7:].strip():
        return auth[7:].strip()
    return request.headers.get("x-api-key") or None


async def _limit(bucket: str, subject: str, check_only: bool = False) -> None:
    from . import settings

    limit = ratelimit.limit_for(settings.load(), bucket)
    fn = ratelimit.check if check_only else ratelimit.count
    await fn(redis_kc(), time.time(), bucket, subject, limit)


async def _key_info(h: str, ip: str) -> dict[str, Any] | None:
    now = _state["clock"]()
    hit = _cache.get(h)
    if hit and now - hit[0] < CACHE_S:
        return hit[1]
    if now - _neg.get(h, -CACHE_S) < CACHE_S:
        return None
    await _limit("keyfail", ip, check_only=True)
    info = await _ll().key_info(h)
    if info is None:
        _cache.pop(h, None)
        if len(_neg) >= NEG_MAX:
            for k, at in list(_neg.items()):
                if now - at >= CACHE_S:
                    del _neg[k]
            if len(_neg) >= NEG_MAX:
                _neg.clear()
        _neg[h] = now
        await _limit("keyfail", ip)
        return None
    _cache[h] = (now, info)
    return info


def _usable(info: dict[str, Any]) -> bool:
    if info.get("blocked") or info.get("deleted_at") or info.get("status") == "deleted":
        return False  # LiteLLM 1.109.1 still answers /key/info for deleted keys
    expires = info.get("expires")
    if expires:
        try:
            return datetime.fromisoformat(str(expires).replace("Z", "+00:00")) > datetime.now(UTC)
        except ValueError:
            return False
    return True


async def api_key_principal(request: Request) -> Principal:
    """API key from `Authorization: Bearer` or `x-api-key`, checked with LiteLLM `/key/info` (cached 15 s,
    busted over `Channel.KEY_CACHE`); user from the key's `kc_user`, group and role from the membership store.
    Rate-limited per client IP and per key (module docstring)."""
    memo = request.scope.setdefault("state", {})
    if MEMO in memo:
        return cast(Principal, memo[MEMO])
    ip = ratelimit.client_ip(request)
    await _limit("keyip", ip)
    secret = _secret(request)
    if not secret:
        raise _unauthenticated()
    h = key_hash(secret)
    info = await _key_info(h, ip)
    user_id = (info.get("metadata") or {}).get("kc_user") if info else None
    if not info or not user_id or not _usable(info):
        raise _unauthenticated()
    try:
        mirror: dict[str, str] = await redis_kc().hgetall(keys.user(user_id=str(user_id)))  # type: ignore[assignment,misc]
    except state.REDIS_ERRORS as e:
        raise KeyConnectError(503, Code.UNAVAILABLE, "KeyConnect is busy, try again shortly") from e
    caller = state.parse_caller(str(user_id), mirror)
    if caller is None or not caller.enabled:
        raise _unauthenticated()
    await _limit("key", h)
    one = caller.group_state == "one" and bool(caller.group_id)
    memo[MEMO] = Principal(
        caller.user_id,
        caller.group_id if one else None,
        cast(GroupState, caller.group_state),
        mirror.get("is_admin") == "1",
        "api_key",
        key_hash=h,
    )
    return cast(Principal, memo[MEMO])


ApiKeyUser = Annotated[Principal, Depends(api_key_principal)]


# ---- background service: Channel.KEY_CACHE listener (registered in services._register_all)


async def _listen() -> None:
    while True:
        try:
            pubsub = ledger_client.connect(_settings_url(), timeout_s=None).pubsub()  # type: ignore[arg-type]
            await pubsub.subscribe(Channel.KEY_CACHE)
            clear_cache()  # anything missed while not subscribed
            async for msg in pubsub.listen():
                if msg.get("type") == "message":
                    on_bust(msg["data"])
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("key cache listener lost redis-kc; retrying", exc_info=True)
            clear_cache()
            await asyncio.sleep(1)


def _settings_url() -> str:
    from . import settings

    return settings.load().redis_url


async def start() -> None:
    _state["task"] = asyncio.create_task(_listen(), name="key-cache-bust")


async def stop() -> None:
    task = _state.pop("task", None)
    if isinstance(task, asyncio.Task):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
