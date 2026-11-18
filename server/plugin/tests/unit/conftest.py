"""Unit fixtures: in-memory redis-kc and a `seed` helper writing mirror state the way keyconnect-api does."""

from types import SimpleNamespace

import fakeredis
import pytest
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
