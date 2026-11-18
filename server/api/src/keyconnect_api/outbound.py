"""Outbound fetch guard for external provider and catalog fetches (gateway-runtime, web-security 10.3). WP-gateway.

Every fetch: host on the caller's allowlist, `https` only, every resolved address public (no private,
link-local, loopback, ULA, ...), the connection made to the validated address (Host header and TLS SNI keep
the name, so the certificate is checked against it), no redirects, 30 s total timeout, body size cap.
Internal services (LiteLLM, Keycloak, Redis) and the operator webhook do not use this module. Provider calls
(accounts `ProviderClient`, security review 14.2 M4) use it with the hosts of the provider definition.
"""

import asyncio
import ipaddress
import logging
import socket
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

log = logging.getLogger("keyconnect.outbound")
Resolver = Callable[[str], Awaitable[list[str]]]


class OutboundRefused(Exception):
    """Refused before any connection (scheme, host, address)."""


class OutboundFailed(Exception):
    """The fetch ran and failed (TLS, redirect, timeout, size cap, transport error)."""


@dataclass(frozen=True)
class Policy:
    hosts: frozenset[str]
    max_bytes: int
    timeout_s: float = 30.0
    private_ok: frozenset[str] = frozenset()  # tests only: hosts allowed to resolve to non-public addresses


async def system_resolve(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return sorted({str(i[4][0]) for i in infos})


def ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context()


def _refuse(host: str, why: str) -> OutboundRefused:
    log.warning("outbound fetch refused: host=%s reason=%s", host, why)
    return OutboundRefused(f"{host}: {why}")


def _fail(host: str, why: str) -> OutboundFailed:
    log.warning("outbound fetch failed: host=%s reason=%s", host, why)
    return OutboundFailed(f"{host}: {why}")


async def fetch(
    url: str,
    policy: Policy,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json: object = None,
    content: bytes | None = None,
    resolver: Resolver = system_resolve,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.Response:
    """The response with its body read (at most `policy.max_bytes`); raises OutboundRefused / OutboundFailed."""
    u = httpx.URL(url)
    host = u.host
    if u.scheme != "https":
        raise _refuse(host, f"scheme {u.scheme}")
    if host not in policy.hosts:
        raise _refuse(host, "host not allowlisted")
    try:
        addrs = await resolver(host)
    except OSError as e:
        raise _fail(host, f"dns {e}") from e
    if not addrs:
        raise _refuse(host, "no address")
    for a in addrs:
        if not ipaddress.ip_address(a).is_global and host not in policy.private_ok:
            raise _refuse(host, f"non-public address {a}")
    target = u.copy_with(host=addrs[0])
    hdrs = {**(headers or {}), "host": u.netloc.decode()}
    async with httpx.AsyncClient(
        transport=transport or httpx.AsyncHTTPTransport(verify=ssl_context()),
        timeout=policy.timeout_s,
        follow_redirects=False,
    ) as client:
        req = client.build_request(
            method, target, headers=hdrs, json=json, content=content, extensions={"sni_hostname": host}
        )
        try:
            async with asyncio.timeout(policy.timeout_s):
                resp = await client.send(req, stream=True)
                try:
                    if resp.is_redirect:
                        raise _fail(host, f"redirect {resp.status_code} not followed")
                    body = bytearray()
                    async for chunk in resp.aiter_bytes():  # decoded: caps gzip bombs too
                        body += chunk
                        if len(body) > policy.max_bytes:
                            raise _fail(host, f"body over {policy.max_bytes} bytes")
                finally:
                    await resp.aclose()
        except TimeoutError as e:
            raise _fail(host, f"timeout {policy.timeout_s:g} s") from e
        except httpx.HTTPError as e:
            raise _fail(host, f"{type(e).__name__}: {e}") from e
    kept = [(k, v) for k, v in resp.headers.multi_items() if k not in ("content-encoding", "content-length")]
    return httpx.Response(resp.status_code, headers=kept, content=bytes(body), request=req)
