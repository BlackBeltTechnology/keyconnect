"""L1: running low (share-requests "The queue reports running low") and the spare tokens' accounts with their
percent ("The queue lists the spare tokens' accounts"), askable room ("Askable accounts carry their room")."""

import pytest
from keyconnect_api.accounts import store as account_store
from keyconnect_api.db.models import Account, AppEventRow, User
from keyconnect_api.sharing import hooks, low, mirror, rules, sweep
from keyconnect_plugin.ledger import keys
from sqlalchemy import select

L = rules.Left
H = 3_600_000


def test_not_low_above_15():
    assert rules.running_low([L(40.0, "7d", 9)]) is None
    assert rules.running_low([L(16.0, "7d", 9)]) is None


def test_low_takes_the_item_with_the_most_left():
    got = rules.running_low([L(8.0, "7d", 9), L(3.0, "5h", 4)])
    assert got == {"kind": "low", "left_pct": 8, "window": "7d", "window_label": "week", "reset_ms": 9}


def test_out_when_everything_is_used():
    assert rules.running_low([L(0.0, "7d", 9), L(0.0, "5h", 4)]) == {
        "kind": "out",
        "left_pct": 0,
        "window": "5h",
        "window_label": "5-hour window",
        "reset_ms": 4,
    }


def test_unknown_usage_counts_as_not_low_and_nothing_before_spare_is_not_low():
    assert rules.running_low([L(None, None, None), L(3.0, "5h", 4)]) is None
    assert rules.running_low([]) is None


# ------------------------------------------------------------------------------------------- with redis-kc
async def _mirror(world, *accounts):
    async with world.sessions() as s:
        for aid in accounts:
            a = await s.get(Account, aid)
            await account_store.mirror(world.redis, a, None)
        await mirror.everything(s)
        await s.commit()
    await hooks.drain()


async def _use(world, aid, window, used, reset_ms=None, length_s=None):
    now = int(world.clock() * 1000)
    length_s = length_s or {"5h": 18000, "7d": 604800}[window]
    await world.redis.sadd(keys.account_windows(account_id=str(aid)), window)
    await world.redis.hset(
        keys.window(account_id=str(aid), window=window),
        mapping={
            "used_pct": used,
            "reset_ms": reset_ms or now + 2 * H,
            "observed_ms": now,
            "length_s": length_s,
            "source": "header",
        },
    )


async def _gift_use(world, aid, gid, window, used, reset_ms=None):
    now = int(world.clock() * 1000)
    await world.redis.hset(
        keys.attribution(account_id=str(aid), window=window, reset_ms=reset_ms or now + 2 * H), f"gift:{gid}", used
    )


async def _queue(world, user):
    async with world.sessions() as s:
        out = await low.queue_extras(s, world.redis, user, "g-platform", int(world.clock() * 1000))
        await s.commit()
    return out


async def test_spare_lists_other_members_shared_accounts_with_the_group_room(world):
    await world.rules(highestLimit=80)
    c1 = await world.account("ben", "Claude1", limit_pct=70, windows=())
    glm = await world.account("priya", "GLM Coding Plan", status="needs_login", windows=())
    off = await world.account("kenji", "Private", windows=())
    async with world.sessions() as s:
        (await s.get(Account, off)).sharing_enabled = False
        await s.commit()
    mine = await world.account("tomas", "Mine", windows=())
    await world.account("olga", "Other group", windows=())
    await _mirror(world, c1, glm, off, mine)
    await _use(world, c1, "7d", 16.0)
    await _use(world, c1, "5h", 34.0)
    spare = (await _queue(world, "tomas"))["spare"]
    assert [(x["label"], x["owner"]["name"], x["left_pct"], x["needs_sign_in"]) for x in spare] == [
        ("Claude1", "Ben", 36.0, False),
        ("GLM Coding Plan", "Priya", None, True),
    ]


async def test_low_from_a_gift_and_own_account(world):
    mine = await world.account("tomas", "Mine", windows=())
    ben = await world.account("ben", "Claude1", windows=())
    g = await world.gift(ben, "tomas", 10)
    await _mirror(world, mine, ben)
    await _use(world, mine, "7d", 97.0)
    await _use(world, ben, "7d", 20.0)
    await _gift_use(world, ben, g, "7d", 2.0)
    got = await _queue(world, "tomas")
    assert got["low"]["kind"] == "low" and got["low"]["left_pct"] == 8 and got["low"]["window_label"] == "week"


async def _events(world, type_):
    async with world.sessions() as s:
        return list((await s.execute(select(AppEventRow).where(AppEventRow.type == type_))).scalars())


async def test_sweep_emits_low_once_per_window_and_respects_the_switch(world):
    ben = await world.account("ben", "Claude1", windows=())
    g = await world.gift(ben, "tomas", 20)
    await _mirror(world, ben)
    await _use(world, ben, "7d", 20.0)
    await _gift_use(world, ben, g, "7d", 8.0)  # 12% left
    await sweep.tick()
    await _gift_use(world, ben, g, "7d", 12.0)  # 8% left, same window
    await sweep.tick()
    await hooks.drain()
    rows = await _events(world, "queue.low")
    assert [(r.user_id, r.payload["left_pct"], r.payload["group_name"]) for r in rows] == [("tomas", 12, "platform")]
    await _gift_use(world, ben, g, "7d", 20.0)
    await sweep.tick()
    await sweep.tick()
    await hooks.drain()
    assert len(await _events(world, "queue.out")) == 1


async def test_sweep_silent_with_running_low_off(world):
    ben = await world.account("ben", "Claude1", windows=())
    g = await world.gift(ben, "tomas", 20)
    await _mirror(world, ben)
    await _use(world, ben, "7d", 20.0)
    await _gift_use(world, ben, g, "7d", 12.0)
    async with world.sessions() as s:
        (await s.get(User, "tomas")).notification_prefs = {"running_low": False}
        await s.commit()
    await sweep.tick()
    await hooks.drain()
    assert await _events(world, "queue.low") == []
    assert (await _queue(world, "tomas"))["low"]["left_pct"] == 8  # the queue still reports it


@pytest.mark.parametrize(("given", "left"), [(6, 54.0), (0, 60.0)])
async def test_askable_carries_its_room(world, api, given, left):
    a = await world.account("ben", "Claude Max", limit_pct=60)
    if given:
        await world.gift(a, "priya", given)
    api.as_("tomas")
    rows = (await api.get("/api/app/group/accounts")).json()
    assert [(r["label"], r["left_pct"]) for r in rows] == [("Claude Max", left)]
