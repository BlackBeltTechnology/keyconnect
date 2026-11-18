"""Helpers for the router spikes (imported by conftest.py and the tests)."""

import json
import time
import uuid

import httpx
import redis
from kcstack import FAKE_INTERNAL, LITELLM, REDIS_KC_PORT


class Spike:
    """redis-kc control of the spike strategy + its event log."""

    def __init__(self):
        self.r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT, decode_responses=True)

    def reset(self):
        for k in self.r.keys("kc:spike:*"):
            self.r.delete(k)

    def prefer(self, *ids: str):
        self.r.set("kc:spike:prefer", ",".join(ids))

    def honour_exclusions(self, on: bool):
        self.r.set("kc:spike:honour_exclusions", "1" if on else "0")

    def no_reinstall(self, on: bool):
        self.r.set("kc:spike:no_reinstall", "1" if on else "0")

    def events(self, model: str | None = None, replica: str | None = None) -> list[dict]:
        out = [json.loads(e) for e in self.r.lrange("kc:spike:events", 0, -1)]
        return [
            e for e in out if (model is None or e["model"] == model) and (replica is None or e["replica"] == replica)
        ]

    def installs(self, replica: str | None = None) -> list[dict]:
        out = [json.loads(e) for e in self.r.lrange("kc:spike:installs", 0, -1)]
        return [e for e in out if replica is None or e["replica"] == replica]


class Deployments:
    """Adds deployments through replica A's /model/new; deletes them all afterwards."""

    def __init__(self, admin):
        self.admin = admin
        self.ids: list[str] = []

    def add(self, model_name: str, dep_id: str, *, upstream: str, api_key: str, replica: str = "a", **params):
        r = self.admin[replica].post(
            "/model/new",
            json={
                "model_name": model_name,
                "litellm_params": {"model": upstream, "api_base": FAKE_INTERNAL, "api_key": api_key, **params},
                "model_info": {"id": dep_id},
            },
        )
        assert r.status_code == 200, r.text
        self.ids.append(dep_id)
        return dep_id

    def cleanup(self):
        for i in self.ids:
            self.admin["a"].post("/model/delete", json={"id": i})


def uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6]}"


def chat(master_key: str, replica: str, model: str, *, stream: bool = False, timeout: float = 30) -> httpx.Response:
    return httpx.post(
        f"{LITELLM[replica]}/v1/chat/completions",
        headers={"Authorization": f"Bearer {master_key}"},
        json={"model": model, "messages": [{"role": "user", "content": "hi"}], "stream": stream},
        timeout=timeout,
    )


def poll(fn, timeout: float = 60, interval: float = 0.1):
    """Calls fn() until it returns truthy; returns (value, seconds waited) or (None, timeout)."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        v = fn()
        if v:
            return v, time.monotonic() - t0
        time.sleep(interval)
    return None, timeout


def auth_keys(fake_requests: list[dict]) -> list[str]:
    """The upstream API key of each fake-provider request (Authorization or x-api-key)."""
    out = []
    for q in fake_requests:
        h = {k.lower(): v for k, v in (q.get("headers") or {}).items()}
        out.append(h.get("x-api-key") or h.get("authorization", "").removeprefix("Bearer "))
    return out


def reload_map(admin, replica: str, attempts: int = 20) -> int:
    """POST /reload/model_cost_map, retrying 502s (Docker Desktop bind mounts can briefly serve a torn copy of a
    just-replaced map.json; LiteLLM then refuses it with 502 and keeps its current map). Returns the retries used."""
    for i in range(attempts):
        r = admin[replica].post("/reload/model_cost_map")
        if r.status_code == 200:
            return i
        assert r.status_code == 502, r.text
        time.sleep(0.5)
    raise AssertionError(f"reload kept failing on {replica}: {r.text}")
