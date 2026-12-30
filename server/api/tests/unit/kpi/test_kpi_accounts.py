"""Accounts tab and remaining room (tasks 9.21-9.24, 9.26, 9.45 server half at L1): ledger windows, split,
freshness, rolling 7-day spend, value vs fee, scope me vs group, one room figure per account."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from keyconnect_api.db.models import Account
from keyconnect_api.kpi.ledger import split
from keyconnect_plugin.ledger import keys

from .conftest import NOW, add_rows, ev

NOW_MS = int(NOW * 1000)
MODEL = "anthropic/claude-sonnet-4-5"


@pytest.mark.parametrize(
    ("est", "want"),
    [((20, 15, 10), (20, 15, 10, 15)), ((30, 20, 10), (30, 20, 10, 0)), ((33, 22, 11), (30, 20, 10, 0))],
)
def test_split_against_header_60(est, want):
    got = split(60, *est)
    assert [round(got[k], 9) for k in ("owner_pct", "gifts_pct", "group_pct", "outside_pct")] == list(want)
    assert sum(got.values()) == pytest.approx(60)


async def account(
    sessions, redis, owner: str | None, group: str = "g-platform", plan: str = "subscription_window", **kw
) -> str:
    aid = uuid.uuid4()
    dep = f"dep-{aid.hex[:8]}"
    async with sessions() as s, s.begin():
        s.add(
            Account(
                id=aid,
                owner_id=owner,
                group_id=group,
                provider_id="claude",
                provider_version=1,
                family="anthropic",
                plan=plan,
                label=f"{(owner or 'team').title()}'s Max",
                provider_account_id=f"{owner}-{aid.hex[:6]}",
                deployment_id=dep,
                **kw,
            )
        )
    a = str(aid)
    await redis.sadd(keys.group_accounts(group_id=group), a)
    head = {
        "owner": owner or "",
        "group": group,
        "plan": plan,
        "status": "active",
        "deployment_id": dep,
        "sharing": "1",
    }
    head["limit_pct"] = "100"
    if kw.get("weekly_budget_usd"):
        head["weekly_budget_usd"] = str(kw["weekly_budget_usd"])
    await redis.hset(keys.account(account_id=a), mapping=head)
    await redis.sadd(keys.account_models(account_id=a), MODEL)
    return a


async def window(redis, a: str, name: str, used: float, age_s: float, length_s: int, attr: dict | None = None):
    reset = NOW_MS + 3_600_000
    await redis.sadd(keys.account_windows(account_id=a), name)
    await redis.hset(
        keys.window(account_id=a, window=name),
        mapping={"used_pct": used, "reset_ms": reset, "observed_ms": NOW_MS - int(age_s * 1000), "length_s": length_s},
    )
    if attr:
        await redis.hset(keys.attribution(account_id=a, window=name, reset_ms=str(reset)), mapping=attr)


async def test_windows_split_and_freshness(api, sessions, redis):
    a = await account(sessions, redis, "ana")
    await window(redis, a, "5h", 60, 2 * 3600 - 60, 5 * 3600, {"own": 20, "gift:g1": 15, "spare:ben": 10})
    await window(redis, a, "7d", 30, 2 * 3600 + 1, 7 * 86400)
    r = await api.get("/api/web/kpi/accounts")
    (acct,) = r.json()["accounts"]
    w5, w7 = acct["windows"]
    assert (w5["window"], w5["used_pct"], w5["outside_pct"], w5["group_pct"]) == ("5h", 60, 15, 10)
    assert (w7["window"], w7["used_pct"]) == ("7d", None)  # 2 h 0 m 1 s old: "Usage unknown"
    assert acct["fee_usd"] is None and acct["spend_7d_usd"] is None and acct["owner"]["name"] == "Ana"
    assert acct["provider_name"] == "Claude"  # the account name is the title, the provider under it


async def test_dollar_plan_rolling_week_and_value_vs_fee(api, sessions, redis):
    a = await account(sessions, redis, "ana", plan="metered", weekly_budget_usd=150)
    old = NOW_MS - 7 * 86_400_000 - 60_000
    await redis.zadd(keys.spend(account_id=a), {"r1|40": old, "r2|50": NOW_MS - 3_600_000, "r3|40": NOW_MS - 60_000})
    b = await account(sessions, redis, "ana", subscription_fee_usd=Decimal("200"))
    t = datetime.fromtimestamp(NOW, UTC)
    await add_rows(
        sessions,
        [
            ev(ts=t - timedelta(days=2), account_id=uuid.UUID(b), cost_list_usd=600),
            ev(ts=t - timedelta(hours=1), account_id=uuid.UUID(b), cost_list_usd=12),
            ev(ts=t - timedelta(days=20), account_id=uuid.UUID(b), cost_list_usd=99),  # last month
        ],
    )
    got = {x["id"]: x for x in (await api.get("/api/web/kpi/accounts")).json()["accounts"]}
    assert (got[a]["spend_7d_usd"], got[a]["weekly_budget_usd"], got[a]["windows"]) == (90, 150, [])
    assert (got[b]["value_this_month_usd"], got[b]["fee_usd"]) == (612, 200)


async def test_scope_me_has_own_accounts_only(api, sessions, redis):
    mine = await account(sessions, redis, "ana")
    await account(sessions, redis, "ben")
    await account(sessions, redis, "olga", "g-data")
    me = [x["id"] for x in (await api.get("/api/web/kpi/accounts", params={"scope": "me"})).json()["accounts"]]
    assert me == [mine]
    group = (await api.get("/api/web/kpi/accounts", params={"scope": "group"})).json()["accounts"]
    assert sorted(x["owner"]["user_id"] for x in group) == ["ana", "ben"]


async def test_spare_use_counts_under_group(api, sessions, redis):
    b = await account(sessions, redis, "ben")
    await window(redis, b, "5h", 10, 60, 5 * 3600, {"spare:ana": 4})
    await add_rows(sessions, [ev(ts=datetime.fromtimestamp(NOW - 60, UTC), source="spare", cost_list_usd=1)])
    (acct,) = (await api.get("/api/web/kpi/accounts", params={"scope": "group"})).json()["accounts"]
    assert (acct["windows"][0]["group_pct"], acct["windows"][0]["gifts_pct"]) == (4, 0)
    ana = (await api.get("/api/web/kpi/people", params={"scope": "group"})).json()["people"][0]
    assert ana["used_from_others_pct"] == 100


async def test_room_one_figure_per_account(api, sessions, redis):
    a = await account(sessions, redis, "ben")
    b = await account(sessions, redis, "cara")
    await window(redis, a, "5h", 70, 60, 5 * 3600)
    await window(redis, b, "5h", 75, 60, 5 * 3600)
    await add_rows(sessions, [ev(ts=datetime.fromtimestamp(NOW - 60, UTC), model=MODEL, ttft_ms=10, latency_ms=20)])
    body = (await api.get("/api/web/kpi/performance")).json()
    (row,) = body["models"]
    assert sorted((x["room"], x["unit"]) for x in row["room"]) == [
        (25, "pct"),
        (30, "pct"),
    ]  # spare room, no taper above 20%


async def test_accounts_without_an_owner_are_listed(api, sessions, redis):
    team = await account(sessions, redis, None)
    r = await api.get("/api/web/kpi/accounts", params={"scope": "group"})
    assert r.status_code == 200, r.text
    assert [(x["id"], x["owner"], x["shared_all"]) for x in r.json()["accounts"]] == [(team, None, False)]
