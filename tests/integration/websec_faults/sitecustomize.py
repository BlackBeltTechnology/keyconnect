"""WP-websec fault for a throwaway LiteLLM (`test_websec_logs.py`, E165): with `KC_WEBSEC_HOOK_RAISE=1` the
KeyConnect pre-call hook raises while the request (`data`, with the prompt and the caller's key) is in scope."""

import importlib.abc
import importlib.util
import os
import sys

if os.environ.get("KC_WEBSEC_HOOK_RAISE") == "1":

    class _Patch(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name != "keyconnect_plugin.hooks":
                return None
            sys.meta_path.remove(self)
            spec = importlib.util.find_spec(name)
            load = spec.loader.exec_module

            def exec_module(module):
                load(module)

                async def raising(self, user_api_key_dict, cache, data, call_type):
                    request = data  # noqa: F841 (in scope for any traceback-with-locals printer)
                    raise RuntimeError("injected: KeyConnect pre-call hook failure")

                module.KeyConnectHandler.async_pre_call_hook = raising

            spec.loader.exec_module = exec_module
            return spec

    sys.meta_path.insert(0, _Patch())
