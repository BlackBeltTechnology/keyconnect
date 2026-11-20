"""Base URL policy for user-entered provider endpoints (subscription-accounts "Every LiteLLM provider is connectable").

A user-entered `api_base` (Ollama, vLLM, LM Studio, Azure, OpenAI-compatible) is called by LiteLLM, so it must not
reach the KeyConnect network. Default: https and every resolved address public. A host (exact name, `.suffix`) or
network (CIDR) in the admin allowlist `connect.allowedBaseHosts` may be http and private. Loopback, link-local,
RFC 1918 and compose service names (single-label hosts) are refused unless allowlisted. keyconnect-api checks at
connect; the routing strategy re-resolves and re-checks before each request to such a deployment (DNS rebinding).
Shared by keyconnect-api and the plugin; `refused` is pure, `check` resolves.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Iterable
from urllib.parse import urlsplit

Resolver = Callable[[str], Awaitable[list[str]]]


async def resolve(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({str(i[4][0]) for i in infos})


def _ip(s: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(s.split("%", 1)[0])
    except ValueError:
        return None


def _listed(host: str, addrs: Iterable[str], allowed: Iterable[str]) -> bool:
    ips = [a for a in (_ip(x) for x in addrs) if a is not None]
    for entry in allowed:
        e = entry.strip().lower()
        if not e:
            continue
        if "/" in e or _ip(e) is not None:
            try:
                net = ipaddress.ip_network(e, strict=False)
            except ValueError:
                continue
            if ips and all(a in net for a in ips):
                return True
        elif host == e or (e.startswith(".") and host.endswith(e)):
            return True
    return False


def refused(url: str, addrs: list[str], allowed: Iterable[str]) -> str | None:
    """Why `url` may not be used as a provider endpoint (None = allowed). `addrs`: the host's resolved addresses."""
    try:
        u = urlsplit(url.strip())
        host = (u.hostname or "").lower().rstrip(".")
        _ = u.port
    except ValueError:
        return "not a valid address"
    if u.scheme not in ("http", "https") or not host or u.username or u.password:
        return "enter an http(s) address without user name or password"
    if _listed(host, addrs if _ip(host) is None else [host], allowed):
        return None
    if u.scheme != "https":
        return "only https addresses can be used (an admin can allow this host)"
    ip = _ip(host)
    if ip is None and ("." not in host or host.endswith((".local", ".internal", ".localhost")) or host == "localhost"):
        return "local or internal host names can't be used (an admin can allow this host)"
    candidates = [ip] if ip is not None else [_ip(a) for a in addrs]
    if not candidates or any(a is None or not a.is_global for a in candidates):
        return "this address is private or unreachable (an admin can allow this host)"
    return None


async def check(url: str, allowed: Iterable[str], resolver: Resolver = resolve) -> str | None:
    """`refused` with the host resolved now; a host that does not resolve is refused."""
    host = (urlsplit(url.strip()).hostname or "") if url else ""
    addrs: list[str] = []
    if host and _ip(host) is None:
        try:
            addrs = await resolver(host)
        except (OSError, UnicodeError):
            addrs = []
    return refused(url, addrs, allowed)
