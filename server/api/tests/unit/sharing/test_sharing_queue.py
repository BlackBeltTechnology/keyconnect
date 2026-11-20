"""L1: the queue (8.19, 8.20, 8.48 and reorder), stopping a gift, and the redis-kc mirror the strategy reads."""

from keyconnect_api.db.models import Account, AuditEvent
from keyconnect_api.sharing import hooks, queue, refresh_queue, rules
from keyconnect_plugin.ledger import keys
from sqlalchemy import select


def test_new_own_account_joins_after_last_own():
    # Ben reordered to Gift-A, Own-1, spare; connects Own-2
    assert rules.normalize_queue(["gift:A", "own:1", "spare"], ["1", "2"], ["A"]) == [
        "gift:A",
        "own:1",
        "own:2",
        "spare",
    ]
    # Priya has no own accounts and a gift; connects her first account -> item 1
    assert rules.normalize_queue(["gift:A", "spare"], ["1"], ["A"]) == ["own:1", "gift:A", "spare"]
    # spec: GLM, Claude, Copilot(gift), spare + Gemini
    assert rules.normalize_queue(["own:g", "own:c", "gift:cp", "spare"], ["g", "c", "ge"], ["cp"]) == [
        "own:g",
        "own:c",
        "own:ge",
        "gift:cp",
        "spare",
    ]


def test_new_gift_joins_before_spare_and_ended_gift_leaves():
    q = ["own:1", "gift:A", "own:2", "spare"]
    assert rules.normalize_queue(q, ["1", "2"], ["A", "B"]) == ["own:1", "gift:A", "own:2", "gift:B", "spare"]
    assert rules.normalize_queue(q, ["1", "2"], []) == ["own:1", "own:2", "spare"]


def test_order_must_be_exact_permutation_with_spare_last():
    current = ["own:1", "gift:A", "gift:B", "spare"]
    bad = [
        ["own:1", "gift:A", "spare"],  # missing Gift-B
        ["own:1", "gift:A", "gift:A", "spare"],  # Gift-A twice
        ["own:1", "gift:A", "gift:X", "spare"],  # foreign gift
        ["own:1", "gift:A", "spare", "gift:B"],  # spare before Gift-B
    ]
    for order in bad:
        try:
            rules.check_order(current, order)
        except rules.Invalid:
            continue
        raise AssertionError(order)
    rules.check_order(current, ["gift:B", "own:1", "gift:A", "spare"])


def _items(q):
    out = []
    for i in q:
        out.append(
            {
                "kind": i["kind"],
                **({"account_id": i["account_id"]} if i.get("account_id") else {}),
                **({"gift_id": i["gift_id"]} if i.get("gift_id") else {}),
            }
        )
    return out


async def test_reorder_route_rejects_and_keeps_order(api, world):
    o1 = await world.account("ben", label="Own-1")
    k = await world.account("kenji")
    t = await world.account("tomas")
    await world.gift(k, "ben", 10, approved_s=1)
    await world.gift(t, "ben", 10, approved_s=2)
    api.as_("ben")
    current = (await api.get("/api/app/queue")).json()["items"]
    assert [i["kind"] for i in current] == ["own", "gift", "gift", "spare"]
    assert current[0]["account_id"] == str(o1)
    items = _items(current)
    foreign = {"kind": "gift", "gift_id": "00000000-0000-0000-0000-000000000009"}
    for order in (
        [items[0], items[1], items[3]],
        [items[0], items[1], items[1], items[3]],
        [items[0], items[1], foreign, items[3]],
        [items[0], items[1], items[3], items[2]],
    ):
        r = await api.put("/api/app/queue", json={"items": order})
        assert r.status_code == 400, order
    assert _items((await api.get("/api/app/queue")).json()["items"]) == items
    new = [items[2], items[0], items[1], items[3]]
    r = await api.put("/api/app/queue", json={"items": new})
    assert r.status_code == 200 and _items(r.json()["items"]) == new
    await hooks.drain()
    assert await world.redis.lrange(keys.queue(user_id="ben"), 0, -1) == [
        f"gift:{new[0]['gift_id']}",
        f"own:{o1}",
        f"gift:{new[2]['gift_id']}",
        "spare",
    ]


async def test_refresh_queue_after_new_own_account(api, world):
    o1 = await world.account("ben", label="Own-1")
    k = await world.account("kenji")
    g = await world.gift(k, "ben", 10)
    api.as_("ben")
    q = _items((await api.get("/api/app/queue")).json()["items"])
    await api.put("/api/app/queue", json={"items": [q[1], q[0], q[2]]})  # Gift-A, Own-1, spare
    o2 = await world.account("ben", label="Own-2")
    async with world.sessions() as s:
        await refresh_queue(s, "ben")
        await s.commit()
    await hooks.drain()
    assert await world.redis.lrange(keys.queue(user_id="ben"), 0, -1) == [
        f"gift:{g}",
        f"own:{o1}",
        f"own:{o2}",
        "spare",
    ]


async def test_stop_gift_leaves_queue_mirror_and_audit(api, world):
    a = await world.account("ben", label="Claude Max 20x")
    g = await world.gift(a, "tomas", 15)
    async with world.sessions() as s:
        await queue.ensure(s, "tomas")
        await s.commit()
    await hooks.drain()
    assert await world.redis.lrange(keys.queue(user_id="tomas"), 0, -1) == [f"gift:{g}", "spare"]
    api.as_("priya")
    assert (await api.delete(f"/api/app/gifts/{g}")).status_code == 404  # not the giver
    api.as_("ben")
    assert (await api.delete(f"/api/app/gifts/{g}")).status_code == 204
    await hooks.drain()
    assert await world.redis.lrange(keys.queue(user_id="tomas"), 0, -1) == ["spare"]
    assert await world.redis.exists(keys.gift(gift_id=str(g))) == 0
    assert await world.redis.smembers(keys.account_gifts(account_id=str(a))) == set()
    api.as_("tomas")
    assert (await api.get("/api/app/gifts")).json() == {"received": [], "given": []}
    async with world.sessions() as s:
        row = (await s.execute(select(AuditEvent))).scalar_one()
    assert (row.actor, row.action, row.before["amount"], row.after["status"]) == ("ben", "gift.end", "15.00", "ended")


async def test_gift_mirror_fields(api, world):
    a = await world.account("ben")
    ask = (await _ask_yes(api, a))["gift"]["gift_id"]
    await hooks.drain()
    h = await world.redis.hgetall(keys.gift(gift_id=ask))
    assert (h["account_id"], h["giver"], h["receiver"], h["unit"], h["status"]) == (
        str(a),
        "ben",
        "priya",
        "pct",
        "active",
    )
    assert h["amount"] == "20.00" and int(h["ends_ms"]) > int(h["approved_ms"])
    assert await world.redis.smembers(keys.account_gifts(account_id=str(a))) == {ask}
    async with world.sessions() as s:
        assert (await s.get(Account, a)) is not None


async def _ask_yes(api, a):
    api.as_("priya")
    ask = (await api.post("/api/app/asks", json={"account_id": str(a), "amount": 20})).json()["ask_id"]
    api.as_("ben")
    return (await api.post(f"/api/app/asks/{ask}/answer", json={"answer": "yes"})).json()


async def test_mirror_writes_never_reorder_with_a_later_commit(world, monkeypatch):
    """X216 (8.41) race: a Yes's mirror write read the gift live, then a disconnect ended it and mirrored DEL
    first; the late Yes write must not bring `kc:gift:*` back (mirror read + write are serialized)."""
    import asyncio

    from keyconnect_api.db.models import Gift
    from keyconnect_api.sharing import mirror
    from keyconnect_plugin.ledger.ops import Ledger

    a = await world.account("ben")
    gid = await world.gift(a, "priya", 10)
    go, calls = asyncio.Event(), []
    real = Ledger.mirror_apply

    async def slow_first(self, ops):
        calls.append(ops)
        if len(calls) == 1:
            await go.wait()
        return await real(self, ops)

    monkeypatch.setattr(Ledger, "mirror_apply", slow_first)
    yes = asyncio.create_task(mirror.sync(gifts=[gid]))  # reads the gift live, stalls before writing
    while not calls:
        await asyncio.sleep(0.01)
    async with world.sessions() as s, s.begin():
        (await s.get(Gift, gid)).status = "ended"
    gone = asyncio.create_task(mirror.sync(gifts=[gid]))
    await asyncio.sleep(0.3)
    go.set()
    await asyncio.gather(yes, gone)
    assert not await world.redis.exists(keys.gift(gift_id=str(gid)))
