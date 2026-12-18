"""L1: the spare-order preview (group-administration "Spare order preview", "Spare order preview shows people tried
first", D9; tasks 4.2, 5.3/6.14 API). It ranks with `routing.explain` on the redis-kc snapshot under the order being
edited, saves and reserves nothing, and names each person tried first who was skipped and why."""

import time
import uuid
from datetime import UTC, datetime

from kc_people import person
from keyconnect_api.db.models import Account
from keyconnect_plugin.ledger import keys

H = 3_600_000
MODEL = "anthropic/claude-sonnet-4-5"


async def _account(db, r, owner, label, *, used, reset_in_ms, sharing=True, limit=80):
    aid = uuid.uuid4()
    dep = f"dep-{aid}"
    async with db() as s:
        s.add(
            Account(
                id=aid,
                owner_id=owner,
                group_id="g-platform",
                provider_id="claude",
                provider_version=1,
                family="anthropic",
                plan="subscription_window",
                label=label,
                provider_account_id=f"{owner}@x",
                limit_pct=limit,
                sharing_enabled=sharing,
                connected_at=datetime.now(UTC),
                deployment_id=dep,
            )
        )
        await s.commit()
    now = int(time.time() * 1000)
    head = {"owner": owner, "group": "g-platform", "provider": "anthropic", "family": "anthropic",
            "plan": "subscription_window", "status": "active", "deployment_id": dep,
            "sharing": "1" if sharing else "0", "limit_pct": str(limit)}  # fmt: skip
    await r.hset(keys.account(account_id=str(aid)), mapping=head)
    await r.sadd(keys.group_accounts(group_id="g-platform"), str(aid))
    await r.sadd(keys.account_models(account_id=str(aid)), MODEL)
    await r.set(keys.deployment_account(deployment_id=dep), str(aid))
    await r.hset(
        keys.window(account_id=str(aid), window="7d"),
        mapping={
            "used_pct": used,
            "reset_ms": now + reset_in_ms,
            "source": "header",
            "observed_ms": now,
            "length_s": 604800,
        },
    )
    await r.sadd(keys.account_windows(account_id=str(aid)), "7d")
    return aid


async def _world(db, redis):
    async with db() as s:
        for uid, name in (("derek", "Derek Hale"), ("johnny", "Johnny Park"), ("mei", "Mei Lin")):
            await person(s, uid, "g-platform", display_name=name)
        await s.commit()
    await redis.hset(keys.user(user_id="bob"), mapping={"group_id": "g-platform", "group_state": "one", "enabled": "1"})
    await _account(db, redis, "derek", "Derek's Claude Max", used=50, reset_in_ms=6 * H)
    await _account(db, redis, "johnny", "Johnny's Claude Max", used=10, reset_in_ms=48 * H)
    await _account(db, redis, "ben", "Claude Max 20x", used=80, reset_in_ms=24 * H)  # at its limit for others


async def _preview(client, ga, order, user="bob"):
    return await client.post(
        "/api/web/group/preview",
        json={"user_id": user, "model": MODEL, "spareOrder": order},
        headers=ga.as_user("ana"),
    )


async def test_preview_follows_the_edit(client, ga, db, redis):
    """ "Preview follows the edit": reset above headroom puts Derek (6 h) above Johnny (2 days)."""
    await _world(db, redis)
    most_room = (await _preview(client, ga, [{"key": "headroom", "dir": "desc"}])).json()
    assert most_room["choice"]["owner"] == "Johnny Park"
    expiring = (await _preview(client, ga, [{"key": "reset", "dir": "asc"}, {"key": "headroom", "dir": "desc"}])).json()
    assert expiring["choice"]["owner"] == "Derek Hale"
    ok = [x["owner"] for x in expiring["ranked"] if x["ok"]]
    assert ok[:2] == ["Derek Hale", "Johnny Park"] and expiring["ranked"][0]["values"]["reset"] is not None
    assert (await client.get("/api/web/group", headers=ga.as_user("ana"))).json()["rules"]["spareOrder"] != [
        {"key": "headroom", "dir": "desc"}
    ]  # nothing saved


async def test_person_tried_first_who_cannot_answer_is_named(client, ga, db, redis):
    """ "Person tried first who cannot answer" + "Person shares nothing"."""
    await _world(db, redis)
    order = [{"key": "owner", "rank": ["ben", "mei"]}, {"key": "reset", "dir": "asc"}]
    body = (await _preview(client, ga, order)).json()
    assert body["choice"]["owner"] == "Derek Hale"
    ben, mei = body["tried_first"]
    assert ben["name"] == "Ben Okafor" and ben["skipped"] == [
        {"label": "Claude Max 20x", "reason": "At its limit for others"}
    ]
    assert mei["note"] == "Shares no account, so this changes nothing" and mei["accounts"] == []


async def test_preview_with_no_account_says_no_room(client, ga, db, redis):
    await redis.hset(keys.user(user_id="bob"), mapping={"group_id": "g-platform", "group_state": "one", "enabled": "1"})
    body = (await _preview(client, ga, [{"key": "reset", "dir": "asc"}])).json()
    assert body["choice"] is None and body["no_room"] is True


async def test_preview_refuses_keys_not_allowed_and_other_members(client, ga, db, redis, svc):
    from keyconnect_api.identity.membership import Actor

    rules = await svc.get_rules("g-platform")
    await svc.set_rules(Actor("boss", "test"), "g-platform", {**rules, "sortKeys": ["reset", "headroom"]})
    r = await _preview(client, ga, [{"key": "owner", "rank": ["ben"]}])
    assert r.status_code == 400
    assert (await _preview(client, ga, [{"key": "reset", "dir": "asc"}], user="priya")).status_code == 404


async def test_preview_options(client, ga, db, redis):
    await _world(db, redis)
    body = (await client.get("/api/web/group/preview-options", headers=ga.as_user("ana"))).json()
    assert body["models"] == [MODEL]
    assert {"user_id": "bob", "name": "Bob Lee", "shares": []} in body["people"]
    assert {"user_id": "derek", "name": "Derek Hale", "shares": ["Derek's Claude Max"]} in body["people"]
