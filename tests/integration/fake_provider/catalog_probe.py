"""Model map reload across LiteLLM replicas (gateway-runtime "Model map reload reaches every replica"; 3.90, 3.96).
Piped to `python - <case>` in the api container by `tests/integration/test_gateway_map_reload.py`; prints one JSON
line.

Real code end to end: a catalog change makes a new served map live (`runtime.build` + `_make_live`, the same steps as
`run_once` after an accepted download; the api processes install it from the `MAP_VERSION` channel), then
`runtime.reconcile` reloads every replica `resolve_all` finds. The only seam is the HTTP transport, which answers
500 to replica 2's `POST /reload/model_cost_map` (once, or every time) and forwards everything else to the real
replicas. The previous live map is restored at the end.
"""

import asyncio
import dataclasses
import json
import logging
import sys
import time

import httpx


class Faulty(httpx.AsyncBaseTransport):
    """`stale`: a replica that cannot load the map also still reports the old one (LiteLLM's own cross-replica
    reload would otherwise bring it up to date within ~30 s)."""

    def __init__(self, ip: str, fails: int, stale: dict | None = None) -> None:
        self.ip, self.fails, self.stale, self.real = ip, fails, stale, httpx.AsyncHTTPTransport()
        self.reloads: list[tuple[str, float, int]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/public/litellm_model_cost_map" and request.url.host == self.ip and self.stale:
            return httpx.Response(200, json=self.stale)
        if request.url.path == "/reload/model_cost_map":
            if request.url.host == self.ip and self.fails:
                self.fails -= 1
                self.reloads.append((request.url.host, time.monotonic(), 500))
                return httpx.Response(500, json={"detail": "fault"})
            r = await self.real.handle_async_request(request)
            self.reloads.append((request.url.host, time.monotonic(), r.status_code))
            return r
        return await self.real.handle_async_request(request)


async def main(case: str) -> dict:
    from keyconnect_api import settings
    from keyconnect_api.catalog import runtime
    from keyconnect_api.db.models import OperatorAlert
    from keyconnect_api.identity import store
    from keyconnect_plugin import servedmap
    from keyconnect_plugin.events import Channel
    from keyconnect_plugin.ledger import client as ledger_client
    from sqlalchemy import select

    sessions, cfg = store.sessions(), settings.load()
    kw = runtime._replicas_kw(cfg)
    replicas = await runtime.resolve_all(kw["host"])
    logged: list[str] = []
    handler = logging.Handler(logging.WARNING)
    handler.emit = lambda rec: logged.append(rec.getMessage())  # type: ignore[method-assign]
    logging.getLogger("keyconnect").addHandler(handler)
    r = ledger_client.connect(cfg.redis_url)

    async def versions() -> list[str | None]:
        out = []
        async with httpx.AsyncClient(timeout=30) as c:
            for ip in replicas:
                resp = await c.get(f"http://{ip}:{kw['port']}/public/litellm_model_cost_map")
                out.append(servedmap.version_of(resp.json()))
        return out

    async def make_live(tweak: float | None) -> str:
        """A catalog change (tweak: one price) or the original map again (None); every api process installs it."""
        digest, base = runtime.load_base(cfg.model_map_dir)
        async with sessions() as s, s.begin():
            md = await runtime._last(s, "models.dev")
            gaps = await runtime._last(s, "openrouter")
            primary = runtime.from_json(md.payload if md else None)
            if tweak is not None:
                k = sorted(primary)[0]
                primary[k] = dataclasses.replace(primary[k], input=tweak)
            payload, version, _ = runtime.build(base, primary, runtime.from_json(gaps.payload if gaps else None))
            await runtime._make_live(s, digest, md.id if md else None, payload, version)
        await r.publish(Channel.MAP_VERSION, json.dumps({"kc_map_version": version}))
        async with httpx.AsyncClient(timeout=30) as c:
            for _ in range(60):
                got = await c.get("http://keyconnect-api:8000/internal/model-cost-map.json")
                if servedmap.version_of(got.json()) == version:
                    break
                await asyncio.sleep(0.5)
        return version

    async def drift_open() -> bool:
        async with sessions() as s:
            q = select(OperatorAlert).where(
                OperatorAlert.incident == "reconcile_drift", OperatorAlert.resolved_at.is_(None)
            )
            return (await s.scalar(q.limit(1))) is not None

    before = (await versions())[0]
    t = Faulty(replicas[-1], 1) if case == "once" else Faulty(replicas[-1], 1000, {servedmap.KEY: {}})
    out: dict = {"replicas": replicas}
    try:
        version = await make_live(round(time.time() % 1000, 3) + 1.0)
        t0 = time.monotonic()
        out["lagging"] = await runtime.reconcile(sessions, version, **kw, transport=t)
        out["elapsed_s"] = round(time.monotonic() - t0, 1)
        out["versions"] = await versions()
        out["new"] = version
        out["reloads"] = [(ip, round(at - t0, 1), st) for ip, at, st in t.reloads]
        out["warnings"] = [m for m in logged if replicas[-1] in m or version in m]
        out["drift_open"] = await drift_open()
        if case == "always":  # the next reconcile (fault gone) retries the reload
            out["next_lagging"] = await runtime.reconcile(sessions, version, **kw)
            out["next_versions"] = await versions()
            out["next_drift_open"] = await drift_open()
    finally:
        restored = await make_live(None)
        await runtime.reconcile(sessions, restored, **kw)
        out["restored"] = (await versions()) == [restored] * len(replicas)
        out["before"] = before
        await r.aclose()
    return out


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main(sys.argv[1]))))
