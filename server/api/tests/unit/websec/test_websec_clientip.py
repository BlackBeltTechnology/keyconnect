"""Client IP comes from the edge (E197, E398, X321; modular-server-deployment): `X-Forwarded-For` is read only when
the TCP peer is the configured edge (`KEYCONNECT_EDGE_PEERS`, hostnames or CIDRs) or a trusted proxy
(`KEYCONNECT_TRUSTED_PROXIES`); the client is the right-most chain address that is neither, so an edge that
replaces the header (Caddy, nginx) and one that appends the trusted hop (Traefik) give the same client. No
hostname is special. The app's middleware rewrites the ASGI client so uvicorn's access log and the rate limits
use it."""

import socket

import httpx
import pytest
from fastapi import FastAPI, Request
from keyconnect_api.security import ratelimit

EDGE_IP, OTHER_IP, LB_IP = "172.18.0.9", "172.18.0.5", "10.20.0.5"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("KEYCONNECT_EDGE_PEERS", raising=False)
    monkeypatch.delenv("KEYCONNECT_TRUSTED_PROXIES", raising=False)
    ratelimit.reset_trust()
    yield
    ratelimit.reset_trust()


def app() -> FastAPI:
    a = FastAPI()

    @a.get("/ip")
    async def ip(request: Request) -> dict:
        return {"client": request.client.host if request.client else None, "limit_ip": ratelimit.client_ip(request)}

    a.add_middleware(ratelimit.ClientIP)
    return a


async def call(peer: str, xff: str | None) -> str:
    t = httpx.ASGITransport(app=app(), client=(peer, 40000))
    async with httpx.AsyncClient(transport=t, base_url="http://api") as c:
        r = await c.get("/ip", headers={"X-Forwarded-For": xff} if xff else {})
        got = r.json()
        assert got["client"] == got["limit_ip"]
        return got["limit_ip"]


@pytest.mark.parametrize(
    ("peer", "xff", "expected"),
    [
        (EDGE_IP, "198.51.100.9", "198.51.100.9"),  # replaced header (Caddy, nginx)
        (EDGE_IP, "1.2.3.4, 198.51.100.9", "198.51.100.9"),  # spoofed left entry, right-most untrusted wins
        (OTHER_IP, "1.2.3.4", OTHER_IP),  # X321: a container on the network cannot spoof
        (EDGE_IP, None, EDGE_IP),
        (EDGE_IP, "not-an-ip", EDGE_IP),
    ],
)
async def test_forwarded_for_only_from_the_edge(monkeypatch, peer, xff, expected):
    monkeypatch.setenv("KEYCONNECT_EDGE_PEERS", f"{EDGE_IP}/32")
    assert await call(peer, xff) == expected


async def test_default_trusts_nobody_and_no_hostname_is_special(monkeypatch):
    def no_lookup(host, *a, **k):
        raise AssertionError(f"resolved {host}")

    monkeypatch.setattr(socket, "getaddrinfo", no_lookup)
    assert await call(EDGE_IP, "1.2.3.4") == EDGE_IP


async def test_appended_chain_from_a_trusted_load_balancer(monkeypatch):
    monkeypatch.setenv("KEYCONNECT_EDGE_PEERS", EDGE_IP)
    monkeypatch.setenv("KEYCONNECT_TRUSTED_PROXIES", "10.20.0.0/16")
    assert await call(EDGE_IP, f"203.0.113.7, {LB_IP}") == "203.0.113.7"  # Traefik appends the trusted hop
    assert await call(EDGE_IP, f"1.2.3.4, 203.0.113.7, {LB_IP}") == "203.0.113.7"  # spoof before the LB's entry


async def test_untrusted_hop_in_the_chain_is_the_client(monkeypatch):
    monkeypatch.setenv("KEYCONNECT_EDGE_PEERS", EDGE_IP)
    assert await call(EDGE_IP, f"203.0.113.7, {LB_IP}") == LB_IP  # LB not trusted: it is the client


async def test_trusted_proxy_peer_without_edge(monkeypatch):
    monkeypatch.setenv("KEYCONNECT_TRUSTED_PROXIES", "10.20.0.0/16")
    assert await call(LB_IP, "203.0.113.7") == "203.0.113.7"


async def test_edge_hostname_is_resolved(monkeypatch):
    monkeypatch.setenv("KEYCONNECT_EDGE_PEERS", "edge.internal")
    calls: list[str] = []

    def lookup(host, *a, **k):
        calls.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (EDGE_IP, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    assert await call(EDGE_IP, "198.51.100.9") == "198.51.100.9"
    assert await call(OTHER_IP, "198.51.100.9") == OTHER_IP
    assert calls == ["edge.internal"]  # cached for 60 s
