"""Rate limits on sensitive endpoints: fixed windows in redis-kc (`kc:api:rate:{bucket}:{subject}:cur`), each
window starting at its first request (value `"<start>:<count>"`, KeyConnect clock, so the L2 test clock works).

Buckets: `signin` per client IP per minute, `api` per signed-in user per minute, `keys` (API key creation) per
user per hour; limits from settings (operator-configurable). Over the limit: 429 with `Retry-After`, and the
request has no effect (checked before the handler). Client IP: `X-Forwarded-For` only when the TCP peer is
Caddy (`proxy` on the compose network), else the peer address; `ClientIP` applies it to every request (logs).
"""

import ipaddress
import socket
import time

from fastapi import Request
from keyconnect_plugin.ledger import keys
from redis.exceptions import RedisError
from starlette.types import ASGIApp, Receive, Scope, Send

from ..errors import rate_limited
from .runtime import Runtime

WINDOWS = {"signin": 60, "api": 60, "keys": 3600}
PROXY_HOST = "proxy"
_proxy: dict[str, object] = {"ips": frozenset(), "at": 0.0}
# KEYS[1] counter; ARGV now, window, ttl -> {start, count} after counting this request
_HIT = """
local v = redis.call('GET', KEYS[1])
local now, window = tonumber(ARGV[1]), tonumber(ARGV[2])
local start, count = now, 0
if v then
  local s, c = string.match(v, '^([^:]+):(%d+)$')
  if s and now < tonumber(s) + window then start, count = tonumber(s), tonumber(c) end
end
count = count + 1
redis.call('SET', KEYS[1], string.format('%.3f', start) .. ':' .. count, 'EX', tonumber(ARGV[3]))
return {string.format('%.3f', start), count}
"""


def _proxy_ips() -> frozenset[str]:
    if time.monotonic() - float(_proxy["at"]) > 60:  # type: ignore[arg-type]
        try:
            ips = frozenset(i[4][0] for i in socket.getaddrinfo(PROXY_HOST, None))
        except OSError:
            ips = frozenset()
        _proxy.update(ips=ips, at=time.monotonic())
    return _proxy["ips"]  # type: ignore[return-value]


def _from_proxy(peer: str, forwarded_for: str) -> str:
    if peer in _proxy_ips():
        try:
            return str(ipaddress.ip_address(forwarded_for.split(",")[-1].strip()))
        except ValueError:
            return peer
    return peer


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    return _from_proxy(peer, request.headers.get("x-forwarded-for", ""))


class ClientIP:
    """ASGI middleware: the client is Caddy's `X-Forwarded-For` when the TCP peer is Caddy, else the peer (uvicorn
    runs without proxy headers). Rewrites the scope in place, so uvicorn's access log shows that address too."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        client = scope.get("client")
        if scope["type"] in ("http", "websocket") and client:
            xff = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"x-forwarded-for"), "")
            ip = _from_proxy(client[0], xff)
            if ip != client[0]:
                scope["client"] = (ip, 0)
        await self.app(scope, receive, send)


def limit_for(rt: Runtime, bucket: str) -> int:
    s = rt.settings
    return {"signin": s.ratelimit_signin_per_min, "api": s.ratelimit_api_per_min, "keys": s.ratelimit_keys_per_hour}[
        bucket
    ]


async def hit(rt: Runtime, bucket: str, subject: str) -> None:
    """Counts one request; raises 429 with Retry-After when the window's limit is exceeded.
    redis-kc down: no limit (the request itself still needs its normal checks)."""
    window = WINDOWS[bucket]
    now = await rt.now()
    key = keys.api_rate(bucket=bucket, subject=subject, window_start="cur")
    try:
        start, count = await rt.redis.eval(_HIT, 1, key, f"{now:.3f}", str(window), str(window * 2 + 3600))  # type: ignore[misc]
    except RedisError:
        return
    if int(count) > limit_for(rt, bucket):
        raise rate_limited(max(1, int(float(start) + window - now + 0.999)))
