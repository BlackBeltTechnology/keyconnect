"""Shared L2 fixtures (stack, fake provider, test clock, LiteLLM admin) for tests/integration and tests/conformance.

`stack` never builds or starts a second stack: it reuses the running one (KC_STACK_UP=1, or the slot's stack answers
healthy). Only KC_STACK_START=1 makes it run `compose up -d --wait --build` itself; that stack is taken down
(`down -v`) when the session ends, however it ends, unless KC_STACK_KEEP=1. Otherwise the session fails fast.
"""

import os
import subprocess
import uuid

import httpx
import kc_test_containers as kct
import pytest
import redis
from kcstack import COMPOSE, FAKE, FAKE_INTERNAL, LITELLM, PROJECT, PROXY, REDIS_KC_PORT, ROOT


def _env() -> dict[str, str]:
    env = {}
    for line in (ROOT / os.environ.get("KC_ENV_FILE", "ops/.env")).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k] = v
    return env


def _healthy() -> bool:
    try:
        return (
            httpx.get(f"{PROXY}/healthz", timeout=3).status_code == 200
            and httpx.get(f"{LITELLM['a']}/health/liveliness", timeout=3).status_code == 200
        )
    except httpx.HTTPError:
        return False


@pytest.fixture(scope="session")
def stack():
    if os.environ.get("KC_STACK_UP") == "1" or _healthy():
        yield _env()
        return
    if os.environ.get("KC_STACK_START") != "1":
        pytest.fail(
            f'no healthy stack (project {PROJECT}, {PROXY}). Start one: eval "$(ops/test-stack.sh env N)"; '
            "ops/test-stack.sh N up -d --wait --build; then run with KC_STACK_UP=1. "
            "Or KC_STACK_START=1 to let the session start (and remove) it."
        )
    down = [*COMPOSE, "down", "-v", "--remove-orphans"]
    keep = os.environ.get("KC_STACK_KEEP") == "1"
    if not keep:
        kct.on_exit(down)
    subprocess.run([*COMPOSE, "up", "-d", "--wait", "--build"], check=True, cwd=ROOT)
    yield _env()
    if not keep:
        kct.cleanup(down)


@pytest.fixture(scope="session")
def master_key(stack) -> str:
    return stack["LITELLM_MASTER_KEY"]


class Fake:
    """Controls the fake provider: fake.set(model, status=429, delay_ms=300, headers={...}, times=1)."""

    def __init__(self):
        self.http = httpx.Client(base_url=FAKE, timeout=10)

    def set(self, model: str = "*", **rule):
        self.http.post("/_control", json={"model": model, **rule}).raise_for_status()

    def requests(self, models: bool = False) -> list[dict]:
        """Logged upstream calls; model-list GETs (an account's hourly allow-list check at the fake) only with
        `models=True`, so they never count as routed requests."""
        log = self.http.get("/_requests").json()
        return log if models else [r for r in log if r.get("path") != "/v1/models"]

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


class KcWorld:
    """KeyConnect state for L2 tests (WP-gateway): members in redis-kc, keys with `kc_user`, accounts whose
    deployments point at the fake provider. Upstream model = account id, so `fake.requests()` names the account."""

    def __init__(self, admin: httpx.Client):
        self.admin = admin
        self.r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT, decode_responses=True)
        self.tag = uuid.uuid4().hex[:6]
        self.model = f"kc-model-{self.tag}"
        self._deployments: list[str] = []
        self._keys: list[str] = []
        self._redis_keys: set[str] = set()

    def id(self, name: str) -> str:
        return f"{name}-{self.tag}"

    def now_ms(self) -> int:
        import time

        return int(time.time() * 1000) + int(self.r.get("kc:test:clock_offset_ms") or 0)

    def _hset(self, key: str, mapping: dict) -> None:
        self.r.hset(key, mapping={k: str(v) for k, v in mapping.items()})
        self._redis_keys.add(key)

    def _sadd(self, key: str, *members: str) -> None:
        self.r.sadd(key, *members)
        self._redis_keys.add(key)

    def user(self, name: str, group: str) -> str:
        uid, gid = self.id(name), self.id(group)
        self._hset(f"kc:user:{uid}", {"group_id": gid, "group_state": "one", "enabled": "1"})
        self._sadd(f"kc:group:{gid}:members", uid)
        return uid

    def key(self, user_id: str) -> str:
        # `kc_key_id` marks it KeyConnect's: WP-sync's reconcile blocks keys without one as foreign (every 5 min)
        meta = {"kc_user": user_id, "kc_key_id": f"kcworld-{self.tag}"}
        r = self.admin.post("/key/generate", json={"metadata": meta})
        r.raise_for_status()
        self._keys.append(r.json()["key"])
        return r.json()["key"]

    def account(
        self,
        name: str,
        owner: str,
        group: str,
        *,
        models: list[str] | None = None,
        used_pct: float = 10.0,
        litellm_params: dict | None = None,
        model_name: str | None = None,
        **fields,
    ) -> str:
        """`litellm_params` replaces the fake OpenAI deployment (`{aid}` in its `model` is the account id);
        `model_name` replaces the world's model group (a wildcard `anthropic/*` as keyconnect-api writes them)."""
        aid, gid, dep = self.id(name), self.id(group), f"dep-{self.id(name)}"
        params = {"model": f"openai/{aid}", "api_base": FAKE_INTERNAL, "api_key": "fake"}
        if litellm_params:
            params = {**litellm_params, "model": litellm_params["model"].format(aid=aid)}
        r = self.admin.post(
            "/model/new",
            json={
                "model_name": model_name or self.model,
                "litellm_params": params,
                "model_info": {"id": dep},
            },
        )
        r.raise_for_status()
        self._deployments.append(dep)
        self._hset(
            f"kc:acct:{aid}",
            {
                "owner": owner,
                "group": gid,
                "provider": "openai",
                "family": "openai",
                "plan": "subscription_window",
                "status": "active",
                "deployment_id": dep,
                "sharing": "1",
                "limit_pct": "60",
                **fields,
            },
        )
        self._sadd(f"kc:group:{gid}:accounts", aid)
        self._sadd(f"kc:acct:{aid}:models", *(models or [self.model]))
        self.r.set(f"kc:deploy:{dep}", aid)
        self._redis_keys.add(f"kc:deploy:{dep}")
        self._hset(
            f"kc:win:{aid}:5h",
            {
                "used_pct": used_pct,
                "reset_ms": self.now_ms() + 3 * 3600 * 1000,
                "source": "header",
                "observed_ms": self.now_ms(),
                "length_s": 18000,
            },
        )
        self._sadd(f"kc:acct:{aid}:windows", "5h")
        self._redis_keys.update(
            {
                f"kc:acct:{aid}:resv",
                f"kc:acct:{aid}:pins",
                f"kc:inflight:{aid}",
                f"kc:cool:{aid}",
                f"kc:coolm:{aid}",
                f"kc:active:{aid}",
                f"kc:spend:{aid}",
            }
        )
        return aid

    def gift(self, name: str, account_id: str, giver: str, receiver: str, amount: float = 20.0) -> str:
        """A live gift of `amount` percent on `account_id` (WP-sharing writes these in production)."""
        gid = self.id(name)
        self._hset(
            f"kc:gift:{gid}",
            {
                "account_id": account_id,
                "giver": giver,
                "receiver": receiver,
                "amount": amount,
                "unit": "pct",
                "status": "active",
                "ends_ms": 0,
                "approved_ms": self.now_ms(),
            },
        )
        self._sadd(f"kc:acct:{account_id}:gifts", gid)
        return gid

    def cool(self, account_id: str, seconds: float) -> int:
        """Puts the account in a ledger cooldown for `seconds`; returns until_ms."""
        until = self.now_ms() + int(seconds * 1000)
        self._hset(f"kc:cool:{account_id}", {"until_ms": until, "reason": "429", "reset_ms": until})
        return until

    def close(self) -> None:
        for dep in self._deployments:
            self.admin.post("/model/delete", json={"id": dep})
        if self._keys:
            self.admin.post("/key/delete", json={"keys": self._keys})
        if self._redis_keys:
            self.r.delete(*self._redis_keys)


@pytest.fixture
def kc(litellm_admin):
    """KcWorld on replica A (WP-gateway)."""
    w = KcWorld(litellm_admin["a"])
    yield w
    w.close()
