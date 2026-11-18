"""Client IP comes from Caddy: `X-Forwarded-For` is taken only from the `proxy` container (E197, E398, X321);
the app's middleware rewrites the ASGI client so uvicorn's access log and the rate limits use it."""

import httpx
import pytest
from fastapi import FastAPI, Request
from keyconnect_api.security import ratelimit

PROXY_IP, OTHER_IP = "172.18.0.9", "172.18.0.5"


@pytest.fixture(autouse=True)
def proxy_ip(monkeypatch):
    monkeypatch.setattr(ratelimit, "_proxy_ips", lambda: frozenset({PROXY_IP}))


def app() -> FastAPI:
    a = FastAPI()

    @a.get("/ip")
    async def ip(request: Request) -> dict:
        return {"client": request.client.host if request.client else None, "limit_ip": ratelimit.client_ip(request)}

    a.add_middleware(ratelimit.ClientIP)
    return a


async def call(peer: str, xff: str | None) -> dict:
    t = httpx.ASGITransport(app=app(), client=(peer, 40000))
    async with httpx.AsyncClient(transport=t, base_url="http://api") as c:
        r = await c.get("/ip", headers={"X-Forwarded-For": xff} if xff else {})
        return r.json()


@pytest.mark.parametrize(
    ("peer", "xff", "expected"),
    [
        (PROXY_IP, "198.51.100.9", "198.51.100.9"),  # Caddy's header (its own client IP decision)
        (PROXY_IP, "1.2.3.4, 198.51.100.9", "198.51.100.9"),  # last hop is the one Caddy wrote
        (OTHER_IP, "1.2.3.4", OTHER_IP),  # X321: a container on the network cannot spoof
        (PROXY_IP, None, PROXY_IP),
        (PROXY_IP, "not-an-ip", PROXY_IP),
    ],
)
async def test_forwarded_for_only_from_caddy(peer, xff, expected):
    got = await call(peer, xff)
    assert got == {"client": expected, "limit_ip": expected}
