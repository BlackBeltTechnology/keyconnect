"""L1: lowering a group's sharing rules clamps stored values (5.14 E1012, 5.86 X144). Trigger is the membership
service's `set_rules` (KeyConnect stores the rules, keyconnect-owns-membership): it stores the new rules and calls
WP-sharing's `apply_bounds` in its transaction (clamp maths: `tests/unit/sharing`)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from keyconnect_api.db.models import Account, AppEventRow, AuditEvent, Gift
from keyconnect_api.errors import KeyConnectError
from keyconnect_api.identity.membership import Actor
from keyconnect_api.sharing import hooks, service
from keyconnect_plugin.ledger import keys
from sqlalchemy import select

T0 = datetime(2026, 1, 5, tzinfo=UTC)
ROOT = Actor("u-root", "test")


def _rules(highest: int) -> dict:
    return {"highestLimit": highest, "defaultLimit": min(50, highest), "biggestGift": min(50, highest)}


@pytest.fixture
async def world(svc, people, sessions, redis):
    service.set_deps(service.Deps(sessions=sessions, redis=redis, clock=lambda: T0.timestamp() + 3600))
    await people.group("G1", "platform")
    await svc.set_rules(ROOT, "G1", _rules(80))
    for uid in ("ana", "ben", "cara", "dan"):
        await people.user(uid, "G1")
    aid = uuid.uuid4()
    gifts = {}
    async with sessions() as s, s.begin():
        s.add(
            Account(
                id=aid,
                owner_id="ana",
                group_id="G1",
                provider_id="claude",
                provider_version=1,
                family="anthropic",
                plan="subscription_window",
                label="Claude Max 20x",
                provider_account_id="ana@x",
                limit_pct=75,
                sharing_enabled=True,
                connected_at=T0,
            )
        )
        await s.flush()
        for i, (who, pct) in enumerate((("ben", 30), ("cara", 20), ("dan", 15))):  # ben oldest, dan newest
            gifts[who] = uuid.uuid4()
            s.add(
                Gift(
                    id=gifts[who],
                    group_id="G1",
                    account_id=aid,
                    giver_id="ana",
                    receiver_id=who,
                    amount=Decimal(pct),
                    unit="pct",
                    status="active",
                    approved_at=T0 + timedelta(seconds=i),
                )
            )
    yield aid, gifts
    await hooks.drain()
    service.set_deps(None)


async def _after_sync(svc, sessions, highest, aid, gifts):
    await svc.set_rules(ROOT, "G1", _rules(highest))
    await hooks.drain()
    async with sessions() as s:
        limit = (await s.get(Account, aid)).limit_pct
        gs = {w: await s.get(Gift, g) for w, g in gifts.items()}
        audits = [a for a in (await s.execute(select(AuditEvent))).scalars() if a.action == "sharing.clamp"]
        events = list((await s.execute(select(AppEventRow))).scalars())
    amounts = {w: (0 if g.status == "ended" else int(g.amount)) for w, g in gs.items()}
    return limit, amounts, audits, {e.user_id for e in events}


async def test_sync_lowered_to_forty_ends_newest_and_shrinks_next(svc, sessions, redis, world):
    """5.14 (E1012): 75 -> 40; Dan's gift ended, Cara 10 %, Ben 30 %; Ana, Cara, Dan notified; 1 audit."""
    aid, gifts = world
    limit, amounts, audits, notified = await _after_sync(svc, sessions, 40, aid, gifts)
    assert limit == 40
    assert amounts == {"ben": 30, "cara": 10, "dan": 0}
    assert len(audits) == 1
    assert {"ana", "cara", "dan"} <= notified
    assert await redis.hget(keys.account(account_id=str(aid)), "limit_pct") == "40"


async def test_sync_lowered_to_fifty_five_shrinks_newest_to_five(svc, sessions, world):
    """5.86 (X144): 75 -> 55; Dan 5 %, Cara 20 %, Ben 30 %; Ana, Ben, Cara, Dan notified; 1 audit."""
    aid, gifts = world
    limit, amounts, audits, notified = await _after_sync(svc, sessions, 55, aid, gifts)
    assert limit == 55
    assert amounts == {"ben": 30, "cara": 20, "dan": 5}
    assert len(audits) == 1
    assert {"ana", "dan"} <= notified


async def test_unchanged_or_invalid_rules_do_not_clamp(svc, sessions, world, monkeypatch):
    from keyconnect_api import sharing

    calls = []

    async def spy(session, group_id):
        calls.append(group_id)
        return 0

    monkeypatch.setattr(sharing, "apply_bounds", spy)
    await svc.set_rules(ROOT, "G1", _rules(80))  # same rules
    with pytest.raises(KeyConnectError, match="Invalid sharing rules"):
        await svc.set_rules(ROOT, "G1", {"highestLimit": 7})  # invalid: refused, the stored rules stay
    assert calls == []
    await svc.set_rules(ROOT, "G1", _rules(60))
    assert calls == ["G1"]


async def test_rules_write_clamps_and_mirrors_before_the_answer_without_litellm(
    svc, sessions, redis, world, fake_litellm
):
    """8.15 (rules effects without the Keycloak sync): lowering highestLimit 80 -> 60 clamps a 75% share to 60 and
    the effective rules with the spare order are in redis-kc when `set_rules` returns, even with LiteLLM down."""
    import json

    aid, _ = world
    fake_litellm.fail["/team/list"] = 503
    fake_litellm.fail["/team/new"] = 503
    order = [{"key": "headroom", "dir": "desc"}]
    await svc.set_rules(ROOT, "G1", {**_rules(60), "spareOrder": order})
    async with sessions() as s:
        assert (await s.get(Account, aid)).limit_pct == 60
    mirrored = json.loads(await redis.get(keys.group_rules(group_id="G1")))
    assert mirrored["highestLimit"] == 60 and mirrored["spareOrder"] == order
    assert await redis.hget(keys.account(account_id=str(aid)), "limit_pct") == "60"


async def test_rules_write_with_a_stale_compare_token_is_refused(svc, sessions, world):
    """D6: read-modify-write with a compare token; the second save gets 409 and the stored rules stay."""
    from keyconnect_api.identity.membership import rules_token

    current = await svc.get_rules("G1")
    token = rules_token(current)
    await svc.set_rules(ROOT, "G1", {**current, "defaultLimit": 40}, expected=token)
    with pytest.raises(KeyConnectError) as e:
        await svc.set_rules(ROOT, "G1", {**current, "defaultLimit": 30}, expected=token)
    assert e.value.status == 409 and e.value.message == "Changed by someone else, reload"
    assert (await svc.get_rules("G1"))["defaultLimit"] == 40
