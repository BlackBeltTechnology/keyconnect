"""redis-kc connection setup shared by the plugin and keyconnect-api.

`redis` comes from the LiteLLM image in the gateway (the plugin installs `--no-deps`) and from
keyconnect-api's own dependencies. A command slower than `COMMAND_TIMEOUT_S` counts as "redis-kc
unavailable" (quota: slow ledger), so the hot path never waits longer. Lua ops listed in `keys.OPS` are
added by WP-gateway as `ledger/lua/<op>.lua` and loaded with `register_script`.
"""

import os

import redis
import redis.asyncio

URL_ENV = "KEYCONNECT_REDIS_URL"
COMMAND_TIMEOUT_S = 0.5


class MissingLedgerUrl(RuntimeError):
    """KEYCONNECT_REDIS_URL is not set: there is no compose-name default (modular-server-deployment)."""


class LedgerUnavailable(Exception):
    """redis-kc failed or exceeded COMMAND_TIMEOUT_S: run degraded (own accounts only)."""


def url(env: dict[str, str] | None = None) -> str:
    e = os.environ if env is None else env
    if not (value := e.get(URL_ENV)):
        raise MissingLedgerUrl(f"{URL_ENV} is not set")
    return value


def connect(redis_url: str | None = None, timeout_s: float = COMMAND_TIMEOUT_S) -> redis.asyncio.Redis:
    """Async client (strategy, hooks, keyconnect-api request handlers). Strings in, strings out."""
    return redis.asyncio.Redis.from_url(
        redis_url or url(), decode_responses=True, socket_timeout=timeout_s, socket_connect_timeout=timeout_s
    )


def connect_sync(redis_url: str | None = None, timeout_s: float = COMMAND_TIMEOUT_S) -> redis.Redis:
    """Sync client (startup checks, jobs, `clock.now`)."""
    return redis.Redis.from_url(
        redis_url or url(), decode_responses=True, socket_timeout=timeout_s, socket_connect_timeout=timeout_s
    )


async def publish(r: redis.asyncio.Redis, channel: str, payload: str) -> None:
    """PUBLISH, repeated once on a connection that died while idle (redis-kc restarted): revokes and role changes must
    reach every replica, and hearing them twice is harmless. The clients retry nothing else (a repeated reservation
    could count twice)."""
    try:
        await r.publish(channel, payload)
    except redis.exceptions.ConnectionError:  # the client dropped that connection: this one is new
        await r.publish(channel, payload)
