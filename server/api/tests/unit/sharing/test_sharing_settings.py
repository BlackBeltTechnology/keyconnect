"""L1: owner sharing settings `PUT /api/app/accounts/{id}/sharing` (plan features 7.5, limit bounds 7.36,
7.37, minimum from gifts 8.4) and its redis-kc mirror."""

from decimal import Decimal

from keyconnect_api.db.models import Account
from keyconnect_api.identity import rules as identity_rules
from keyconnect_api.sharing import hooks, rules
from keyconnect_plugin.ledger import keys


async def _put(api, a, user="ben", **body):
    api.as_(user)
    return await api.put(f"/api/app/accounts/{a}/sharing", json={"sharing_enabled": True, **body})


async def _stored(world, a):
    async with world.sessions() as s:
        acc = await s.get(Account, a)
        return acc.sharing_enabled, acc.limit_pct, acc.leftovers_enabled


async def test_plan_features_rejected(api, world):
    prepaid = await world.account("ben", plan="prepaid", budget=50, limit_pct=60, windows=())
    rated = await world.account("ben", plan="rate_limited", limit_pct=None, windows=())
    unl = await world.account("ben", plan="unlimited", limit_pct=None, windows=())
    before = [await _stored(world, a) for a in (prepaid, rated, unl)]
    assert (await _put(api, prepaid, leftovers_enabled=True)).status_code == 400
    assert (await _put(api, rated, limit_pct=60)).status_code == 400
    assert (await _put(api, unl, limit_pct=10)).status_code == 400
    assert [await _stored(world, a) for a in (prepaid, rated, unl)] == before
    assert (await _put(api, unl)).status_code == 200  # on/off only


async def test_limit_bounds(api, world):
    a = await world.account("ben", limit_pct=60)
    results = {}
    for v in (5, 10, 15, 75, 80, 85, 62):
        r = await _put(api, a, limit_pct=v)
        results[v] = r.status_code == 200
        if not results[v]:
            assert r.status_code in (400, 422)
    assert results == {5: False, 10: True, 15: True, 75: True, 80: True, 85: False, 62: False}
    assert (await _stored(world, a))[1] == 80


async def test_provider_bound(api, world):
    await world.rules(providerHighestLimit={"claude": 50})
    a = await world.account("ben", limit_pct=40)
    assert (await _put(api, a, limit_pct=50)).status_code == 200
    assert (await _put(api, a, limit_pct=55)).status_code == 400
    base = dict(identity_rules.DEFAULTS)
    verdict = {
        b: identity_rules.validate({**base, "providerHighestLimit": {"claude": b}}) is None for b in (5, 10, 80, 85)
    }
    assert verdict == {5: False, 10: True, 80: True, 85: False}


async def test_limit_cannot_drop_below_gifts(api, world):
    a = await world.account("ben", limit_pct=60)
    for who, pct in (("tomas", 16), ("priya", 20)):  # 36%
        await world.gift(a, who, pct)
    assert (await _put(api, a, limit_pct=35)).status_code == 400
    assert (await _put(api, a, limit_pct=40)).status_code == 200
    small = await world.account("ben", limit_pct=60)
    await world.gift(small, "tomas", 10)
    assert rules.limit_bounds(identity_rules.DEFAULTS, None, Decimal(10))[0] == 10
    assert (await _put(api, small, limit_pct=10)).status_code == 200
    usd = await world.account("ben", plan="metered", budget=50, limit_pct=60, windows=())
    await world.gift(usd, "tomas", "7.50", unit="usd")  # 15% of $50
    assert (await _put(api, usd, limit_pct=10)).status_code == 400
    assert (await _put(api, usd, limit_pct=15)).status_code == 200
    usd2 = await world.account("ben", plan="metered", budget=50, limit_pct=60, windows=())
    await world.gift(usd2, "tomas", "8", unit="usd")
    await world.gift(usd2, "priya", "5", unit="usd")  # 26% -> 30
    assert (await _put(api, usd2, limit_pct=25)).status_code == 400
    assert (await _put(api, usd2, limit_pct=30)).status_code == 200


async def test_owner_only_and_mirror_applies_on_next_request(api, world):
    a = await world.account("ben", limit_pct=60)
    assert (await _put(api, a, user="priya", limit_pct=40)).status_code == 404
    r = await _put(api, a, sharing_enabled=False, limit_pct=40)
    assert r.json() == {"sharing_enabled": False, "limit_pct": 40, "leftovers_enabled": False}
    await hooks.drain()
    head = await world.redis.hgetall(keys.account(account_id=str(a)))
    assert (head["sharing"], head["limit_pct"], head["leftovers"]) == ("0", "40", "0")
    assert int(await world.redis.get(keys.mirror_version())) >= 1


async def test_partial_update_changes_only_the_sent_field(api, world):
    """desktop-client "Settings save as you change them" (9.4): each control saves alone, so the route takes
    partial bodies; a field left out keeps its stored value."""
    a = await world.account("ben", limit_pct=60)
    api.as_("ben")
    url = f"/api/app/accounts/{a}/sharing"
    assert (await api.put(url, json={"leftovers_enabled": True})).json() == {
        "sharing_enabled": True,
        "limit_pct": 60,
        "leftovers_enabled": True,
    }
    assert (await api.put(url, json={"limit_pct": 70})).status_code == 200
    assert (await api.put(url, json={"sharing_enabled": False})).status_code == 200
    assert await _stored(world, a) == (False, 70, True)
    assert (await api.put(url, json={})).status_code == 200  # nothing sent, nothing changed
    assert await _stored(world, a) == (False, 70, True)
