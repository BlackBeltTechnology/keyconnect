"""Fault injection for a throwaway LiteLLM container (WP-gateway L2, `test_gateway_faults.py`).

Mounted read-only and put on PYTHONPATH, so Python imports it at startup:
- `KC_FAULT_IMPORT=1`: importing `keyconnect_plugin.hooks` raises (gateway-runtime 3.80).
- `KC_FAULT_INSTALL_FLAG=<path>`: `Router.set_custom_routing_strategy` raises while that file exists (3.79);
  the test creates and removes the file with `docker exec`.
- `KC_FAULT_REDIS_PROXY=<port>:<host>:<port>`: a TCP proxy on 127.0.0.1 that delays every client->server chunk
  by the milliseconds in `/tmp/kc-redis-delay-ms` (0 when absent); point `KEYCONNECT_REDIS_URL` at it (3.94).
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

_flag = os.environ.get("KC_FAULT_INSTALL_FLAG")
if _flag:
    from litellm.router_deprecated import DeprecatedRouterMembers

    _orig = DeprecatedRouterMembers.set_custom_routing_strategy

    def _maybe_fail(self, strategy):
        if os.path.exists(_flag):
            raise RuntimeError("injected: set_custom_routing_strategy fails")
        return _orig(self, strategy)

    DeprecatedRouterMembers.set_custom_routing_strategy = _maybe_fail
