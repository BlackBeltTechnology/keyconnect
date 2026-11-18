"""API-key callers of keyconnect-api's own `/v1` routes (`/v1/models*`, `/v1/messages/count_tokens`). WP-gateway.

The key is checked with LiteLLM `/key/info` (never a custom key check, identity spec), cached 15 s per key
hash and busted at once by a `Channel.KEY_CACHE` message (revoke, group move) on every replica. Owner =
the key's `kc_user` metadata; group and role come from the redis-kc membership mirror on every call.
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

log = logging.getLogger("keyconnect.keyauth")
CACHE_S = 15.0
_state: dict[str, Any] = {"ll": None, "redis": None, "clock": time.monotonic}
_cache: dict[str, tuple[float, dict[str, Any]]] = {}  # key hash -> (fetched at, /key/info)


def configure(ll: LiteLLM | None, r: aioredis.Redis | None) -> None:
    """Tests: install the LiteLLM client and redis-kc connection (None = build from settings)."""
    _state["ll"], _state["redis"] = ll, r


def set_clock(clock: Callable[[], float] | None) -> None:
    _state["clock"] = clock or time.monotonic


def clear_cache() -> None:
    _cache.clear()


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


async def _key_info(h: str) -> dict[str, Any] | None:
    now = _state["clock"]()
    hit = _cache.get(h)
    if hit and now - hit[0] < CACHE_S:
        return hit[1]
    info = await _ll().key_info(h)
    if info is None:
        _cache.pop(h, None)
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
    busted over `Channel.KEY_CACHE`); user from the key's `kc_user`, group and role from the membership store."""
    secret = _secret(request)
    if not secret:
        raise _unauthenticated()
    h = key_hash(secret)
    info = await _key_info(h)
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
    one = caller.group_state == "one" and bool(caller.group_id)
    return Principal(
        caller.user_id,
        caller.group_id if one else None,
        cast(GroupState, caller.group_state),
        mirror.get("is_admin") == "1",
        "api_key",
        key_hash=h,
    )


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
