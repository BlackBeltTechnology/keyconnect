"""Fault injection for a throwaway LiteLLM container (WP-gateway L2, `test_gateway_faults.py`).

Mounted read-only and put on PYTHONPATH, so Python imports it at startup:
- `KC_FAULT_IMPORT=1`: importing `keyconnect_plugin.hooks` raises (gateway-runtime 3.80).
- `KC_FAULT_INSTALL_FLAG=<path>`: `Router.set_custom_routing_strategy` raises while that file exists (3.79);
  the test creates and removes the file with `docker exec`.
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

_flag = os.environ.get("KC_FAULT_INSTALL_FLAG")
if _flag:
    from litellm.router_deprecated import DeprecatedRouterMembers

    _orig = DeprecatedRouterMembers.set_custom_routing_strategy

    def _maybe_fail(self, strategy):
        if os.path.exists(_flag):
            raise RuntimeError("injected: set_custom_routing_strategy fails")
        return _orig(self, strategy)

    DeprecatedRouterMembers.set_custom_routing_strategy = _maybe_fail
