"""Rate limits on sensitive endpoints: fixed windows in redis-kc (`kc:api:rate:{bucket}:{subject}:cur`), each
window starting at its first request (value `"<start>:<count>"`, KeyConnect clock, so the L2 test clock works).

Buckets: `signin` per client IP per minute, `api` per signed-in user per minute, `keys` (API key creation) per
user per hour; on the API-key routes (`keyauth`) `key` per key hash, `keyip` per client IP and `keyfail` (unknown
keys looked up) per client IP, each per minute; `logins` (sign-in starts, subject `all`) per 10 minutes for the
whole deployment, which bounds the 10-minute login records in redis-kc; `streamcheck` (the public edge stream
check) per client IP per minute, fixed at 6; `ga_invite` (new users, invites, invite links) and `ga_write` (other
group-admin writes) per group admin per hour; `ga_refused` (audit rows of refused group-admin attempts, fixed 30) per
user per hour; `join` (invite link lookups and accepts) per client IP and `joinuser`
per user per minute; other limits from settings
(operator-configurable). Over the limit: 429 with `Retry-After`, and the request has no effect (checked before
the handler). Client IP: `X-Forwarded-For` only when the TCP peer is the edge (`KEYCONNECT_EDGE_PEERS`, hostnames
re-resolved every 60 s, or CIDRs) or a trusted proxy (`KEYCONNECT_TRUSTED_PROXIES`); the client is the right-most
chain address that is neither, else the peer address; `ClientIP` applies it to every request (logs). `keyauth`
counts with its own redis-kc connection and the wall clock (`count`/`check`).
"""

import ipaddress
import socket
import time

import redis.asyncio as aioredis
from fastapi import Request
from keyconnect_plugin.ledger import keys
from redis.exceptions import RedisError
from starlette.types import ASGIApp, Receive, Scope, Send

from ..errors import rate_limited
from ..settings import Settings
from ..settings import load as load_settings
from .runtime import Runtime

WINDOWS = {
    "signin": 60,
    "api": 60,
    "keys": 3600,
    "key": 60,
    "keyip": 60,
    "keyfail": 60,
    "logins": 600,
    "streamcheck": 60,
    "device": 60,  # device sign-in start + poll per address (routes/device.py)
    "devicecode": 60,  # wrong device user codes per address
    "plugin": 60,
    "ga_invite": 3600,
    "ga_write": 3600,
    "ga_refused": 3600,  # refused group-admin attempts written to the audit log per user (routes/web/group.py)
    "join": 60,
    "joinuser": 60,
}
GA_REFUSED_PER_HOUR = 30  # audit rows of refused group-admin attempts per user; more are refused without a row
STREAM_CHECK_PER_MIN = 6  # public edge stream check per client IP (fixed: it carries nothing)
Net = ipaddress.IPv4Network | ipaddress.IPv6Network
_trust: dict[str, object] = {"nets": (), "at": None}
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


def reset_trust() -> None:
    _trust.update(nets=(), at=None)


def _nets(entry: str) -> list[Net]:
    try:
        return [ipaddress.ip_network(entry, strict=False)]
    except ValueError:
        pass
    try:  # a hostname: every address it resolves to
        return [ipaddress.ip_network(i[4][0]) for i in socket.getaddrinfo(entry, None)]
    except OSError:
        return []


def _trusted() -> tuple[Net, ...]:
    at = _trust["at"]
    if at is None or time.monotonic() - float(at) > 60:  # type: ignore[arg-type]
        s = load_settings()
        entries = [e.strip() for e in f"{s.edge_peers},{s.trusted_proxies}".split(",") if e.strip()]
        _trust.update(nets=tuple(n for e in entries for n in _nets(e)), at=time.monotonic())
    return _trust["nets"]  # type: ignore[return-value]


def _is_trusted(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, nets: tuple[Net, ...]) -> bool:
    return any(ip.version == n.version and ip in n for n in nets)


def _from_proxy(peer: str, forwarded_for: str) -> str:
    nets = _trusted()
    try:
        if not nets or not _is_trusted(ipaddress.ip_address(peer), nets):
            return peer
        chain = [ipaddress.ip_address(p.strip()) for p in forwarded_for.split(",") if p.strip()]
    except ValueError:
        return peer
    for ip in reversed(chain):  # right-most address that is neither the edge nor a trusted proxy
        if not _is_trusted(ip, nets):
            return str(ip)
    return str(chain[0]) if chain else peer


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


def limit_for(s: Settings, bucket: str) -> int:
    return {
        "signin": s.ratelimit_signin_per_min,
        "api": s.ratelimit_api_per_min,
        "keys": s.ratelimit_keys_per_hour,
        "key": s.ratelimit_key_per_min,
        "keyip": s.ratelimit_key_ip_per_min,
        "keyfail": s.ratelimit_key_fail_per_min,
        "logins": s.ratelimit_logins_per_10min,
        "streamcheck": STREAM_CHECK_PER_MIN,
        "plugin": s.ratelimit_plugin_writes_per_min,
        "ga_invite": s.ratelimit_group_invites_per_hour,
        "ga_write": s.ratelimit_group_writes_per_hour,
        "ga_refused": GA_REFUSED_PER_HOUR,
        "join": s.ratelimit_join_per_min,
        "joinuser": s.ratelimit_join_per_min,
    }[bucket]


async def hit(rt: Runtime, bucket: str, subject: str) -> None:
    """Counts one request; raises 429 with Retry-After when the window's limit is exceeded.
    redis-kc down: no limit (the request itself still needs its normal checks)."""
    await count(rt.redis, await rt.now(), bucket, subject, limit_for(rt.settings, bucket))


async def count(r: aioredis.Redis, now: float, bucket: str, subject: str, limit: int) -> None:
    """`hit` without a Runtime (callers with their own redis-kc connection and clock)."""
    window = WINDOWS[bucket]
    key = keys.api_rate(bucket=bucket, subject=subject, window_start="cur")
    try:
        start, n = await r.eval(_HIT, 1, key, f"{now:.3f}", str(window), str(window * 2 + 3600))  # type: ignore[misc]
    except RedisError:
        return
    if int(n) > limit:
        raise rate_limited(max(1, int(float(start) + window - now + 0.999)))


async def check(r: aioredis.Redis, now: float, bucket: str, subject: str, limit: int) -> None:
    """429 when the current window is already at its limit, without counting (count only what then happens)."""
    key = keys.api_rate(bucket=bucket, subject=subject, window_start="cur")
    try:
        v = await r.get(key)
    except RedisError:
        return
    if v:
        start, n = (float(x) for x in (v.decode() if isinstance(v, bytes) else str(v)).split(":"))
        if now < start + WINDOWS[bucket] and n >= limit:
            raise rate_limited(max(1, int(start + WINDOWS[bucket] - now + 0.999)))
