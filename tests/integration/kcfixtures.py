"""Shared L2 fixtures (stack, fake provider, test clock, LiteLLM admin) for tests/integration and tests/conformance.

Set KC_STACK_UP=1 to reuse a stack you already started; otherwise the session starts it (and leaves it running).
"""

import os
import subprocess
import uuid

import httpx
import pytest
import redis
from kcstack import COMPOSE, FAKE, FAKE_INTERNAL, LITELLM, REDIS_KC_PORT, ROOT


def _env() -> dict[str, str]:
    env = {}
    for line in (ROOT / os.environ.get("KC_ENV_FILE", "ops/.env")).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k] = v
    return env


@pytest.fixture(scope="session")
def stack():
    if os.environ.get("KC_STACK_UP") != "1":
        subprocess.run([*COMPOSE, "up", "-d", "--wait", "--build"], check=True, cwd=ROOT)
    return _env()


@pytest.fixture(scope="session")
def master_key(stack) -> str:
    return stack["LITELLM_MASTER_KEY"]


class Fake:
    """Controls the fake provider: fake.set(model, status=429, delay_ms=300, headers={...}, times=1)."""

    def __init__(self):
        self.http = httpx.Client(base_url=FAKE, timeout=10)

    def set(self, model: str = "*", **rule):
        self.http.post("/_control", json={"model": model, **rule}).raise_for_status()

    def requests(self) -> list[dict]:
        return self.http.get("/_requests").json()

    def reset(self):
        self.http.post("/_reset").raise_for_status()


@pytest.fixture
def fake(stack):
    f = Fake()
    f.reset()
    yield f
    f.reset()


class Clock:
    """Moves the test clock of every service (KEYCONNECT_TEST_CLOCK=1) by writing the offset to redis-kc."""

    KEY = "kc:test:clock_offset_ms"

    def __init__(self):
        self.r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT)

    def advance(self, seconds: float):
        self.r.incrby(self.KEY, int(seconds * 1000))

    def offset_ms(self) -> int:
        return int(self.r.get(self.KEY) or 0)

    def reset(self):
        self.r.delete(self.KEY)


@pytest.fixture
def clock(stack):
    c = Clock()
    c.reset()
    yield c
    c.reset()


@pytest.fixture
def litellm_admin(master_key):
    """Master-key client per replica: litellm_admin['a'].post('/model/new', json=...)."""
    clients = {
        k: httpx.Client(base_url=v, headers={"Authorization": f"Bearer {master_key}"}, timeout=30)
        for k, v in LITELLM.items()
    }
    yield clients
    for c in clients.values():
        c.close()


@pytest.fixture
def fake_deployment(litellm_admin):
    """Registers a deployment on replica A that points at the fake provider; deletes it afterwards."""
    name = f"fake-{uuid.uuid4().hex[:8]}"
    r = litellm_admin["a"].post(
        "/model/new",
        json={
            "model_name": name,
            "litellm_params": {"model": f"openai/{name}", "api_base": FAKE_INTERNAL, "api_key": "fake"},
            "model_info": {"id": name},
        },
    )
    r.raise_for_status()
    yield name
    litellm_admin["a"].post("/model/delete", json={"id": name})
