"""L1: ask across teams (identity "Ask-only groups never give spare tokens", quota "Who the gate may serve",
gateway-runtime "Model-conditional queue errors"): another group's account is loaded and used only through a gift
the caller received, only on that gift's lane."""

from keyconnect_plugin import routing, state
from keyconnect_plugin.ledger import keys

from .test_routing import CLAUDE, route


async def _gift(r, gift_id, account_id, receiver, amount="10"):
    await r.sadd(keys.account_gifts(account_id=account_id), gift_id)
    await r.hset(
        keys.gift(gift_id=gift_id),
        mapping={
            "account_id": account_id,
            "receiver": receiver,
            "amount": amount,
            "status": "active",
            "ends_ms": "0",
            "approved_ms": "1",
        },
    )


async def test_view_loads_only_the_account_behind_a_foreign_gift(redis_kc, seed):
    await seed.user(redis_kc, "ana", "platform", queue=["gift:GX", "spare"])
    await seed.account(redis_kc, "K", "kenji", "design", [CLAUDE])
    await seed.account(redis_kc, "K2", "kenji", "design", [CLAUDE])  # same group, not gifted to Ana
    await _gift(redis_kc, "GX", "K", "ana")
    caller = await state.load_caller(redis_kc, "ana")
    snap = await state.load(redis_kc, caller, CLAUDE, {"dep-K", "dep-K2"}, "kh", "c1", seed.NOW)
    assert set(snap.accounts) == {"K"}


async def test_foreign_gift_serves_on_its_lane(redis_kc, seed):
    await seed.user(redis_kc, "ana", "platform", queue=["gift:GX", "spare"])
    await seed.account(redis_kc, "K", "kenji", "design", [CLAUDE], windows=(("5h", 10.0),))
    await _gift(redis_kc, "GX", "K", "ana", amount="10")
    d = await route(redis_kc, seed, "ana")
    assert d.choice is not None and d.choice.account.account_id == "K" and d.choice.lane == "gift:GX"


async def test_foreign_account_never_on_spare_lane(redis_kc, seed):
    # Gift used up: the account has room for its own group's spare tokens, but never for Ana.
    await seed.user(redis_kc, "ana", "platform", queue=["gift:GX", "spare"])
    await seed.account(redis_kc, "K", "kenji", "design", [CLAUDE], windows=(("5h", 10.0),))
    await _gift(redis_kc, "GX", "K", "ana", amount="10")
    reset = seed.NOW + 2 * seed.H
    await redis_kc.hset(keys.attribution(account_id="K", window="5h", reset_ms=reset), "gift:GX", "10")
    d = await route(redis_kc, seed, "ana")
    assert d.choice is None and d.refusal.code == "keyconnect_no_room"


async def test_foreign_account_without_a_gift_is_never_chosen(redis_kc, seed):
    await seed.user(redis_kc, "ana", "platform", queue=["gift:GX", "spare"])
    await seed.account(redis_kc, "K", "kenji", "design", [CLAUDE])
    await redis_kc.hset(keys.gift(gift_id="GX"), mapping={"account_id": "K", "receiver": "mei", "amount": "10"})
    await redis_kc.sadd(keys.account_gifts(account_id="K"), "GX")
    d = await route(redis_kc, seed, "ana")
    assert d.choice is None and d.refusal.status == 404 and d.refusal.code == "keyconnect_model_not_available"


async def test_pin_on_a_foreign_account_needs_a_live_gift(redis_kc, seed):
    await seed.user(redis_kc, "ana", "platform", queue=["gift:GX", "spare"])
    await seed.account(redis_kc, "K", "kenji", "design", [CLAUDE])
    await seed.account(redis_kc, "P", "ben", "platform", [CLAUDE])
    await _gift(redis_kc, "GX", "K", "ana")
    await redis_kc.hset(keys.pin(key_hash="kh", conv_hash="c1"), "account_id", "K")
    d = await route(redis_kc, seed, "ana")
    assert d.choice.account.account_id == "K" and not d.choice.sticky and d.choice.lane == "gift:GX"
    await redis_kc.hset(keys.gift(gift_id="GX"), "status", "ended")
    d = await route(redis_kc, seed, "ana")
    assert d.choice.account.account_id == "P" and d.drop_pin


def test_spare_lane_skips_other_groups():
    a = routing.q.Account(
        "K",
        "kenji",
        "design",
        "subscription_window",
        "anthropic",
        deployment_id="dep-K",
        models=frozenset({CLAUDE}),
        sharing=True,
        limit_pct=60.0,
    )
    snap = routing.Snapshot("ana", "platform", {"K": a}, ("spare",))
    d = routing.decide(snap, CLAUDE, {"dep-K"}, 0)
    assert d.choice is None and d.refusal.status == 404


def test_foreign_pin_is_rechecked_as_a_gift():
    g = routing.q.Gift("GX", "ana", 10.0, approved_ms=1, used_pct={"5h": 10.0})
    w = routing.q.Window("5h", 10.0, 10**13, 0, 18000)
    a = routing.q.Account(
        "K",
        "kenji",
        "design",
        "subscription_window",
        "anthropic",
        deployment_id="dep-K",
        models=frozenset({CLAUDE}),
        sharing=True,
        limit_pct=60.0,
        windows=(w,),
        gifts=(g,),
    )
    snap = routing.Snapshot("ana", "platform", {"K": a}, ("gift:GX", "spare"), pin_account="K")
    d = routing.decide(snap, CLAUDE, {"dep-K"}, 1)
    assert d.choice is None  # the gift is used up; the pin does not taper past it
