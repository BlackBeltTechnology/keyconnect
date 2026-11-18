"""Fault injection for a throwaway LiteLLM container (WP-gateway L2, `test_gateway_faults.py`).

Mounted read-only and put on PYTHONPATH, so Python imports it at startup:
- `KC_FAULT_IMPORT=1`: importing `keyconnect_plugin.hooks` raises (gateway-runtime 3.80).
- `KC_FAULT_INSTALL_FLAG=<path>`: `Router.set_custom_routing_strategy` raises while that file exists (3.79);
  the test creates and removes the file with `docker exec`.
- `KC_FAULT_REDIS_PROXY=<port>:<host>:<port>`: a TCP proxy on 127.0.0.1 that delays every client->server chunk
  by the milliseconds in `/tmp/kc-redis-delay-ms` (0 when absent); point `KEYCONNECT_REDIS_URL` at it (3.94).
- `KC_PROBE=1`: counts the plugin's hook calls per `litellm_call_id` and, whenever `/tmp/kc-probe-req` appears,
  writes the router's state (routing/cooldown/retry attributes, cooldown list) and the counts to
  `/tmp/kc-probe.json` (3.11, 3.13); read it with `docker exec`.
- `KC_NET_LOG=1`: every host name resolved is printed to stderr as `KC_NET <host>` (no GitHub fetch, 3.89).
"""

import importlib.abc
import os
import sys

if os.environ.get("KC_FAULT_IMPORT") == "1":

    class _Boom(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name == "keyconnect_plugin.hooks":
                raise ImportError("injected: keyconnect_plugin.hooks fails to import")
            return None

    sys.meta_path.insert(0, _Boom())

if os.environ.get("KC_NET_LOG") == "1":
    import socket

    _getaddrinfo = socket.getaddrinfo

    def _logged(host, *a, **kw):
        print(f"KC_NET {host}", file=sys.stderr, flush=True)
        return _getaddrinfo(host, *a, **kw)

    socket.getaddrinfo = _logged

_proxy = os.environ.get("KC_FAULT_REDIS_PROXY")
if _proxy:
    import asyncio
    import threading

    _lport, _host, _port = _proxy.split(":")

    def _delay_s() -> float:
        try:
            with open("/tmp/kc-redis-delay-ms") as fh:
                return int(fh.read().strip() or 0) / 1000
        except (OSError, ValueError):
            return 0.0

    async def _pipe(src, dst, delay: bool) -> None:
        try:
            while data := await src.read(65536):
                if delay and (d := _delay_s()):
                    await asyncio.sleep(d)
                dst.write(data)
                await dst.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            dst.close()

    async def _serve(reader, writer) -> None:
        try:
            ur, uw = await asyncio.open_connection(_host, int(_port))
        except OSError:
            writer.close()
            return
        await asyncio.gather(_pipe(reader, uw, True), _pipe(ur, writer, False))

    def _run() -> None:
        loop = asyncio.new_event_loop()
        loop.run_until_complete(asyncio.start_server(_serve, "127.0.0.1", int(_lport)))
        loop.run_forever()

    threading.Thread(target=_run, daemon=True, name="kc-redis-delay").start()

if os.environ.get("KC_PROBE") == "1":
    import functools
    import inspect
    import json
    import threading
    import time

    _calls: list[list[str]] = []  # [hook, litellm_call_id]
    _HOOKS = (
        "async_pre_call_hook",
        "async_log_success_event",
        "async_post_call_success_hook",
        "async_post_call_streaming_iterator_hook",
    )

    def _call_id(args, kwargs) -> str:
        for a in (*args, *kwargs.values()):
            if isinstance(a, dict) and a.get("litellm_call_id"):
                return str(a["litellm_call_id"])
        return ""

    def _wrap(name, fn):
        if inspect.isasyncgenfunction(fn):

            @functools.wraps(fn)
            async def gen(*args, **kwargs):
                _calls.append([name, _call_id(args, kwargs)])
                inner = fn(*args, **kwargs)
                try:
                    async for x in inner:
                        yield x
                finally:
                    _calls.append([name + ":closed", _call_id(args, kwargs)])
                    await inner.aclose()

            return gen

        @functools.wraps(fn)
        async def coro(*args, **kwargs):
            _calls.append([name, _call_id(args, kwargs)])
            return await fn(*args, **kwargs)

        return coro

    def _router_state() -> dict:
        ps = sys.modules.get("litellm.proxy.proxy_server")
        r = getattr(ps, "llm_router", None)
        if r is None:
            return {}
        import litellm
        from litellm.router_utils.cooldown_handlers import get_cooldown_deployments

        out: dict = {
            "cooldowns": get_cooldown_deployments(r, None),
            "litellm.disable_cooldowns": repr(litellm.disable_cooldowns),
        }
        # set_custom_routing_strategy binds the strategy's methods (wrapped) on the router: name their owner
        fn = vars(getattr(r, "_core", r)).get("_core_async_get_available_deployment")
        cells = [c.cell_contents for c in (getattr(fn, "__closure__", None) or ())]
        for cand in (fn, getattr(fn, "__wrapped__", None), *cells):
            if hasattr(cand, "__self__"):
                out["custom_strategy"] = type(cand.__self__).__name__
                break
        for k in dir(r):
            if any(w in k for w in ("strategy", "cooldown", "retries", "fallback", "pre_call", "affinity")):
                v = getattr(r, k, None)
                if not callable(v):
                    out[k] = repr(v)[:300]
        return out

    def _probe() -> None:
        patched = False
        while True:
            time.sleep(0.2)
            hooks = sys.modules.get("keyconnect_plugin.hooks")
            inst = getattr(hooks, "proxy_handler_instance", None)
            if not patched and inst is not None:
                for h in _HOOKS:
                    setattr(inst, h, _wrap(h, getattr(inst, h)))
                patched = True
            if os.path.exists("/tmp/kc-probe-req"):
                os.remove("/tmp/kc-probe-req")
                try:
                    state = {"router": _router_state(), "calls": list(_calls), "patched": patched}
                except Exception as e:  # report, do not crash the probe
                    state = {"error": repr(e), "calls": list(_calls)}
                with open("/tmp/kc-probe.tmp", "w") as fh:
                    json.dump(state, fh)
                os.replace("/tmp/kc-probe.tmp", "/tmp/kc-probe.json")

    threading.Thread(target=_probe, daemon=True, name="kc-probe").start()

_flag = os.environ.get("KC_FAULT_INSTALL_FLAG")
if _flag:
    from litellm.router_deprecated import DeprecatedRouterMembers

    _orig = DeprecatedRouterMembers.set_custom_routing_strategy

    def _maybe_fail(self, strategy):
        if os.path.exists(_flag):
            raise RuntimeError("injected: set_custom_routing_strategy fails")
        return _orig(self, strategy)

    DeprecatedRouterMembers.set_custom_routing_strategy = _maybe_fail
