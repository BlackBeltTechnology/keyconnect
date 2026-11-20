"""Replica readiness listener (gateway-runtime "Replica not ready without the ledger", 3.95).

LiteLLM's own `/health/readiness` has no callback hook, so the plugin answers readiness itself on a separate port
inside the LiteLLM process (`KEYCONNECT_READY_PORT`, default 4001; compose network only, never published or
proxied): `GET /ready` is 200 once the replica's first in-memory copy was loaded from a rehydrated redis-kc,
else 503. It stays 200 afterwards: a later redis-kc outage is served in degraded mode from the copy. It is also
503 while LiteLLM's own port (`app_port`, 4000) does not accept connections: the listener starts inside LiteLLM's
startup, before uvicorn binds its port. The compose healthcheck and Caddy's active health check (`health_port`) use
it, so a cold replica gets no traffic.
"""

import asyncio
import contextlib

from keyconnect_plugin.state import Copy

DEFAULT_PORT = 4001
LITELLM_PORT = 4000  # ops/litellm/Dockerfile `--port`
_READ_TIMEOUT_S = 5
_MAX_HEADER_LINES = 100


def _response(status: str, body: bytes) -> bytes:
    head = f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    return head.encode() + body


async def _listening(port: int) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 1)
    except (OSError, TimeoutError):
        return False
    w.close()
    with contextlib.suppress(Exception):
        await w.wait_closed()
    return True


async def serve(
    copy: Copy, port: int, host: str = "0.0.0.0", app_port: int | None = None
) -> asyncio.Server:  # compose network only
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), _READ_TIMEOUT_S)
            for _ in range(_MAX_HEADER_LINES):  # headers are read and ignored
                if (await asyncio.wait_for(reader.readline(), _READ_TIMEOUT_S)) in (b"\r\n", b"\n", b""):
                    break
            method, path = [*line.split(), b"", b""][:2]
            if method in (b"GET", b"HEAD") and path == b"/ready":
                out = (
                    _response("200 OK", b"ready\n")
                    if copy.ready and (app_port is None or await _listening(app_port))
                    else _response("503 Service Unavailable", b"not ready\n")
                )
            else:
                out = _response("404 Not Found", b"")
            writer.write(out)
            await writer.drain()
        except (TimeoutError, ConnectionError):
            pass
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    return await asyncio.start_server(handle, host, port)
