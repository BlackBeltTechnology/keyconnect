"""Spike plugin (tasks 2.1-2.5): a CustomRoutingStrategyBase installed with router.set_custom_routing_strategy.

Loaded into LiteLLM via `litellm_settings.callbacks: kc_spike_router.proxy_handler_instance`
(see tests/spikes/router/spike-config.yaml, mounted by ops/compose.spike-1.yaml).

The CustomLogger's pre-call hook installs the strategy on `proxy_server.llm_router` (and re-installs it
after a router rebuild unless `kc:spike:no_reinstall` is set). The strategy picks the candidate whose
`model_info.id` is in redis-kc `kc:spike:prefer` (comma-separated order), optionally skipping the
deployments that already failed this request (`kc:spike:honour_exclusions` = 1). Every install check and
every strategy call is logged to redis-kc lists `kc:spike:installs` / `kc:spike:events` for the tests.
"""

import json
import os
import socket
import time

import redis.asyncio as aioredis
from litellm.integrations.custom_logger import CustomLogger
from litellm.router import CustomRoutingStrategyBase

REPLICA = os.environ.get("KC_SPIKE_REPLICA", socket.gethostname())
_r = aioredis.Redis(host=os.environ.get("KC_SPIKE_REDIS_HOST", "redis-kc"), port=6379, decode_responses=True)


def _router():
    from litellm.proxy import proxy_server

    return proxy_server.llm_router


def _previous_ids(request_kwargs: dict) -> list:
    out = []
    for key in ("litellm_metadata", "metadata"):
        meta = request_kwargs.get(key) or {}
        for crumb in meta.get("previous_models") or ():
            if isinstance(crumb, dict) and crumb.get("deployment_id"):
                out.append(crumb["deployment_id"])
    return out


class SpikeStrategy(CustomRoutingStrategyBase):
    async def async_get_available_deployment(
        self, model, messages=None, input=None, specific_deployment=False, request_kwargs=None
    ):
        request_kwargs = request_kwargs or {}
        router = _router()
        candidates = list(router.registry().deployments(model) or [])
        ids = [(d.get("model_info") or {}).get("id") for d in candidates]
        prefer = [p for p in (await _r.get("kc:spike:prefer") or "").split(",") if p]
        honour = (await _r.get("kc:spike:honour_exclusions")) == "1"
        previous = _previous_ids(request_kwargs)
        skipped = list(request_kwargs.get("_retry_skipped_deployment_ids") or ())
        excluded = set(previous) | set(skipped) if honour else set()
        order = [i for i in prefer if i in ids] + [i for i in ids if i not in prefer]
        chosen_id = next((i for i in order if i not in excluded), None)
        chosen = next((d for d in candidates if (d.get("model_info") or {}).get("id") == chosen_id), None)
        await _r.rpush(
            "kc:spike:events",
            json.dumps(
                {
                    "replica": REPLICA,
                    "ts": time.time(),
                    "router_id": id(router),
                    "core_type": type(router._core).__name__,
                    "registry_version": router.registry().version,
                    "model": model,
                    "call_id": request_kwargs.get("litellm_call_id"),
                    "candidates": ids,
                    "candidate_models": [(d.get("litellm_params") or {}).get("model") for d in candidates],
                    "previous_ids": previous,
                    "retry_skipped": skipped,
                    "chosen": chosen_id,
                }
            ),
        )
        if chosen is None:
            raise ValueError(f"kc-spike: no deployment for {model}")
        return chosen

    def get_available_deployment(
        self, model, messages=None, input=None, specific_deployment=False, request_kwargs=None
    ):
        raise RuntimeError("kc-spike: sync routing not supported")


class SpikeHandler(CustomLogger):
    def __init__(self):
        super().__init__()
        self.strategy = SpikeStrategy()
        self.installed_on = None  # (router id, the bound selector we installed)

    def installed(self, router) -> bool:
        core = router._core
        fn = core.__dict__.get("_core_async_get_available_deployment")
        return self.installed_on is not None and self.installed_on[0] == id(router) and fn is self.installed_on[1]

    async def ensure_installed(self) -> None:
        router = _router()
        if router is None:
            return
        was = self.installed(router)
        reinstalled = False
        if not was and (await _r.get("kc:spike:no_reinstall")) != "1":
            router.set_custom_routing_strategy(self.strategy)
            self.installed_on = (id(router), router._core.__dict__["_core_async_get_available_deployment"])
            reinstalled = True
        await _r.rpush(
            "kc:spike:installs",
            json.dumps(
                {
                    "replica": REPLICA,
                    "ts": time.time(),
                    "router_id": id(router),
                    "core_id": id(router._core),
                    "core_type": type(router._core).__name__,
                    "core_module": type(router._core).__module__,
                    "was_installed": was,
                    "reinstalled": reinstalled,
                }
            ),
        )

    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        await self.ensure_installed()
        return data


proxy_handler_instance = SpikeHandler()
