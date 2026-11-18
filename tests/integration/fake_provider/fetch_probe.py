"""Outbound fetch caps inside keyconnect-api (web-security "External fetches are SSRF-guarded"; 10.38, 10.39,
10.52, 10.82). Piped to `python - <case>` in the api container by `tests/integration/test_gateway_fetch_caps.py`;
prints one JSON line.

The fake upstream is a raw HTTP server on 127.0.0.1 inside the container. The callers run unchanged (real
policies, real size/time caps, real catalog / Artificial Analysis / OAuth code); only the network seams differ:
`outbound.fetch` gets a resolver answering a public address (the fake is loopback, which the guard refuses by
design) and a transport that delivers to the fake; `ProviderClient` gets an httpx client on the same transport.
Bodies are built in memory (at most 50,000,001 bytes); nothing is written to disk.
"""

import asyncio
import functools
import json
import logging
import resource
import sys
import time

import httpx

MB5, MB50 = 5_000_000, 50_000_000
SENT = {"bytes": 0}


async def serve(behaviour):
    async def handle(reader, writer):
        while (await reader.readline()) not in (b"\r\n", b"\n", b""):
            pass
        try:
            await behaviour(writer)
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()

    return await asyncio.start_server(handle, "127.0.0.1", 0)


def sized(body: bytes, delay_s: float = 0.0):
    async def behaviour(writer):
        await asyncio.sleep(delay_s)
        writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n")
        writer.write(f"content-length: {len(body)}\r\nconnection: close\r\n\r\n".encode())
        for i in range(0, len(body), 1 << 20):
            writer.write(body[i : i + (1 << 20)])
            await writer.drain()
            SENT["bytes"] += len(body[i : i + (1 << 20)])

    return behaviour


async def endless(writer):
    writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ntransfer-encoding: chunked\r\n\r\n")
    chunk = b"x" * 65536
    frame = f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n"
    while SENT["bytes"] < 2_000_000_000:  # stops when the client hangs up; the bound only guards a broken client
        writer.write(frame)
        await writer.drain()
        SENT["bytes"] += len(chunk)


def pad(template: dict, size: int) -> bytes:
    raw = json.dumps(template, separators=(",", ":")).encode()
    assert len(raw) <= size, len(raw)
    return raw + b" " * (size - len(raw))  # trailing whitespace is valid JSON


class Deliver(httpx.AsyncBaseTransport):
    """Sends every request to the fake on 127.0.0.1:port (requests for `only_host` only; others get 404)."""

    def __init__(self, port: int, only_host: str | None = None):
        self.port, self.only_host = port, only_host
        self.inner = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.headers.get("host", request.url.host)
        if self.only_host and host != self.only_host:
            return httpx.Response(404, request=request)
        request.url = httpx.URL(f"http://127.0.0.1:{self.port}{request.url.raw_path.decode()}")
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self.inner.aclose()


async def public(host: str) -> list[str]:
    return ["93.184.216.34"]  # a global address: the guard's address check passes, Deliver does the delivery


def guarded(port: int, only_host: str | None = None):
    from keyconnect_api import outbound

    return functools.partial(outbound.fetch, resolver=public, transport=Deliver(port, only_host))


async def timed_fetch(delay_s: float) -> dict:
    """10.38: the catalog's policy (30 s total) against an answer after `delay_s`."""
    from keyconnect_api import outbound
    from keyconnect_api.catalog import runtime

    srv = await serve(sized(b'{"ok":true}', delay_s))
    t0 = time.monotonic()
    try:
        r = await guarded(srv.sockets[0].getsockname()[1])(runtime.MODELS_DEV_URL, runtime.MD_POLICY)
        out = {"ok": True, "status": r.status_code}
    except outbound.OutboundFailed as e:
        out = {"ok": False, "error": str(e)}
    out["elapsed_s"] = round(time.monotonic() - t0, 2)
    return out


async def catalog(size_delta: int) -> dict:
    """10.39 / 10.52: models.dev's real body padded to 50,000,000 (+ delta) bytes through `catalog.runtime.run_once`."""
    from keyconnect_api import outbound, settings
    from keyconnect_api.catalog import runtime
    from keyconnect_api.db.models import CatalogVersion, ServedMap
    from keyconnect_api.identity import store
    from sqlalchemy import select

    real = await outbound.fetch(runtime.MODELS_DEV_URL, runtime.MD_POLICY)
    body = real.content + b" " * (MB50 + size_delta - len(real.content))
    sessions, cfg = store.sessions(), settings.load()

    async def live() -> str | None:
        async with sessions() as s:
            row = await s.scalar(select(ServedMap).where(ServedMap.live.is_(True)).limit(1))
            return None if row is None else str(row.kc_map_version)

    before = await live()
    logged: list[str] = []
    handler = logging.Handler(logging.WARNING)
    handler.emit = lambda rec: logged.append(rec.getMessage())  # type: ignore[method-assign]
    logging.getLogger("keyconnect").addHandler(handler)
    srv = await serve(sized(body))
    fetch = guarded(srv.sockets[0].getsockname()[1], only_host="models.dev")
    new = await runtime.run_once(sessions, cfg.model_map_dir, cfg.config_file, fetch)
    async with sessions() as s:
        row = await s.scalar(
            select(CatalogVersion)
            .where(CatalogVersion.source == "models.dev")
            .order_by(CatalogVersion.id.desc())
            .limit(1)
        )
    return {
        "size": len(body),
        "accepted": row.accepted,
        "reason": row.reject_reason,
        "model_count": row.model_count,
        "new_version": new,
        "live_before": before,
        "live_after": await live(),
        "logged": [m[:120] for m in logged if "catalog download" in m],
    }


async def insight(size: int) -> dict:
    """10.52: an Artificial Analysis body of `size` bytes through `kpi.insight.run_once` (state saved and restored)."""
    from keyconnect_api.db.models import Setting
    from keyconnect_api.identity import store
    from keyconnect_api.kpi import insight as aa
    from sqlalchemy import delete

    sessions = store.sessions()
    async with sessions() as s, s.begin():
        saved = await s.get(Setting, aa.STATE_KEY)
        saved_value = None if saved is None else dict(saved.value)
        await s.execute(delete(Setting).where(Setting.key == aa.STATE_KEY))
    model = {"slug": "probe-model", "name": "Probe", "evaluations": {}, "pricing": {}}
    srv = await serve(sized(pad({"data": [model]}, size)))
    try:
        ok = await aa.run_once(
            sessions, int(time.time() * 1000), "probe-key", {}, guarded(srv.sockets[0].getsockname()[1])
        )
        async with sessions() as s:
            state = dict((await s.get(Setting, aa.STATE_KEY)).value)
    finally:
        async with sessions() as s, s.begin():
            await s.execute(delete(Setting).where(Setting.key == aa.STATE_KEY))
            if saved_value is not None:
                s.add(Setting(key=aa.STATE_KEY, value=saved_value))
    return {"stored": ok, "attempted": "last_attempt_ms" in state, "ok_recorded": "last_ok_ms" in state}


async def provider(kind: str, size: int | None) -> dict:
    """10.52 / 10.82: Claude's usage endpoint or token refresh answering `size` bytes (None: an endless body)."""
    from keyconnect_api.accounts import definitions, oauth

    d = definitions.shipped()["claude"]
    if size is None:
        behaviour = endless
    elif kind == "usage":
        behaviour = sized(pad({"five_hour": {"utilization": 10.0, "resets_at": None}}, size))
    else:
        behaviour = sized(pad({"access_token": "at", "refresh_token": "rt", "expires_in": 3600}, size))
    srv = await serve(behaviour)
    port = srv.sockets[0].getsockname()[1]
    rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    client = oauth.ProviderClient(transport=Deliver(port), resolver=public)  # the SSRF guard path (14.2 M4)
    t0 = time.monotonic()
    try:
        got = await (client.usage(d, "tok") if kind == "usage" else client.refresh(d, "rt"))
        out = {"ok": True, "keys": sorted(got if isinstance(got, dict) else got.raw)}
    except oauth.ProviderError as e:
        out = {"ok": False, "kind": e.kind, "detail": e.detail}
    await asyncio.sleep(0.2)  # the server notices the hang-up
    out |= {
        "elapsed_s": round(time.monotonic() - t0, 2),
        "server_sent": SENT["bytes"],
        "rss_growth_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - rss0,
    }
    return out


CASES = {
    "fetch_29s": lambda: timed_fetch(29),
    "fetch_31s": lambda: timed_fetch(31),
    "catalog_at": lambda: catalog(0),
    "catalog_over": lambda: catalog(1),
    "aa_at": lambda: insight(MB50),
    "aa_over": lambda: insight(MB50 + 1),
    "usage_at": lambda: provider("usage", MB5),
    "usage_over": lambda: provider("usage", MB5 + 1),
    "oauth_at": lambda: provider("token", MB5),
    "oauth_over": lambda: provider("token", MB5 + 1),
    "oauth_endless": lambda: provider("token", None),
}

if __name__ == "__main__":
    print(json.dumps(asyncio.run(CASES[sys.argv[1]]())))
