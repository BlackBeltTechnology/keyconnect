"""L1: the membership sync clamps stored values when a group's sharing rules are lowered (5.14 E1012, 5.86 X144).
Trigger is the sync itself: the Keycloak attribute `keyconnect.sharing` changes, `sync.groups()` stores the
new rules and calls WP-sharing's `apply_bounds` in its transaction (clamp maths: `tests/unit/sharing`)."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from keyconnect_api.db.models import Account, AppEventRow, AuditEvent, Gift
from keyconnect_api.sharing import hooks, service
from keyconnect_plugin.ledger import keys
from sqlalchemy import select

T0 = datetime(2026, 1, 5, tzinfo=UTC)


def _rules(highest: int) -> str:
    return json.dumps({"highestLimit": highest, "defaultLimit": min(50, highest), "biggestGift": min(50, highest)})


@pytest.fixture
async def world(sync, keycloak, sessions, redis):
    service.set_deps(service.Deps(sessions=sessions, redis=redis, clock=lambda: T0.timestamp() + 3600))
    keycloak.group("G1", "platform", sharing=_rules(80))
    for uid in ("ana", "ben", "cara", "dan"):
        keycloak.user(uid, "G1")
    await sync.full()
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


async def _after_sync(sync, keycloak, sessions, highest, aid, gifts):
    keycloak.group("G1", "platform", sharing=_rules(highest))
    await sync.groups()
    await hooks.drain()
    async with sessions() as s:
        limit = (await s.get(Account, aid)).limit_pct
        gs = {w: await s.get(Gift, g) for w, g in gifts.items()}
        audits = [a for a in (await s.execute(select(AuditEvent))).scalars() if a.action == "sharing.clamp"]
        events = list((await s.execute(select(AppEventRow))).scalars())
    amounts = {w: (0 if g.status == "ended" else int(g.amount)) for w, g in gs.items()}
    return limit, amounts, audits, {e.user_id for e in events}


async def test_sync_lowered_to_forty_ends_newest_and_shrinks_next(sync, keycloak, sessions, redis, world):
    """5.14 (E1012): 75 -> 40; Dan's gift ended, Cara 10 %, Ben 30 %; Ana, Cara, Dan notified; 1 audit."""
    aid, gifts = world
    limit, amounts, audits, notified = await _after_sync(sync, keycloak, sessions, 40, aid, gifts)
    assert limit == 40
    assert amounts == {"ben": 30, "cara": 10, "dan": 0}
    assert len(audits) == 1
    assert {"ana", "cara", "dan"} <= notified
    assert await redis.hget(keys.account(account_id=str(aid)), "limit_pct") == "40"


async def test_sync_lowered_to_fifty_five_shrinks_newest_to_five(sync, keycloak, sessions, world):
    """5.86 (X144): 75 -> 55; Dan 5 %, Cara 20 %, Ben 30 %; Ana, Ben, Cara, Dan notified; 1 audit."""
    aid, gifts = world
    limit, amounts, audits, notified = await _after_sync(sync, keycloak, sessions, 55, aid, gifts)
    assert limit == 55
    assert amounts == {"ben": 30, "cara": 20, "dan": 5}
    assert len(audits) == 1
    assert {"ana", "dan"} <= notified


async def test_unchanged_or_invalid_rules_do_not_clamp(sync, keycloak, sessions, world, monkeypatch):
    from keyconnect_api import sharing

    calls = []

    async def spy(session, group_id):
        calls.append(group_id)
        return 0

    monkeypatch.setattr(sharing, "apply_bounds", spy)
    await sync.groups()  # same attribute value
    keycloak.group("G1", "platform", sharing='{"highestLimit": 7}')  # invalid: last valid stays
    await sync.groups()
    assert calls == []
    keycloak.group("G1", "platform", sharing=_rules(60))
    await sync.groups()
    assert calls == ["G1"]
