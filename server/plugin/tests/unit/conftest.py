"""Unit fixtures: in-memory redis-kc, a `seed` helper writing mirror state the way keyconnect-api does, and the L2
fake provider app served in process (`fake_base`)."""

import importlib.util
import pathlib
import socket
import sys
import threading
import time
from types import SimpleNamespace

import fakeredis
import httpx
import pytest
import uvicorn
from keyconnect_plugin.ledger import keys
from keyconnect_plugin.ledger.ops import Ledger

NOW = 1_700_000_000_000
H = 3_600_000


async def user(r, user_id, group_id, queue=None, state="one"):
    await r.hset(keys.user(user_id=user_id), mapping={"group_id": group_id, "group_state": state, "enabled": "1"})
    await r.sadd(keys.group_members(group_id=group_id), user_id)
    if queue:
        await r.delete(keys.queue(user_id=user_id))
        await r.rpush(keys.queue(user_id=user_id), *queue)


async def account(
    r,
    account_id,
    owner,
    group_id,
    models,
    *,
    plan="subscription_window",
    family="anthropic",
    sharing=True,
    limit=60,
    windows=(("5h", 10.0),),
    now=NOW,
    **fields,
):
    dep = fields.pop("deployment_id", f"dep-{account_id}")
    h = {
        "owner": owner,
        "group": group_id,
        "provider": family,
        "family": family,
        "plan": plan,
        "status": "active",
        "deployment_id": dep,
        "sharing": "1" if sharing else "0",
        "limit_pct": str(limit),
        **fields,
    }
    await r.hset(keys.account(account_id=account_id), mapping={k: str(v) for k, v in h.items()})
    await r.sadd(keys.group_accounts(group_id=group_id), account_id)
    if models:
        await r.sadd(keys.account_models(account_id=account_id), *models)
    await r.set(keys.deployment_account(deployment_id=dep), account_id)
    for name, used in windows:
        await r.hset(
            keys.window(account_id=account_id, window=name),
            mapping={
                "used_pct": used,
                "reset_ms": now + 2 * H,
                "source": "header",
                "observed_ms": now,
                "length_s": 18000,
            },
        )
        await r.sadd(keys.account_windows(account_id=account_id), name)
    return dep


@pytest.fixture
def redis_kc():
    """In-memory redis-kc with Lua (fakeredis + lupa)."""
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
def ledger(redis_kc):
    return Ledger(redis_kc)


@pytest.fixture
def seed():
    return SimpleNamespace(user=user, account=account, NOW=NOW, H=H)


ROOT = pathlib.Path(__file__).resolve().parents[4]


def load_module(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def fake_base():
    """tests/integration/fake_provider served on 127.0.0.1 (uvicorn thread); its base URL."""
    app = load_module("fake_provider_app", ROOT / "tests/integration/fake_provider/app.py").app
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            if httpx.get(f"{base}/healthz", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield base
    server.should_exit = True
    thread.join(timeout=5)
