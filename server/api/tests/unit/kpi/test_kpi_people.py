"""People KPIs list every current member of the scoped group(s), zero usage included (usage-kpis "People KPIs"):
zero rows, sort, own accounts, last sign-in / `signed_in`, removed and disabled members, the latency budget with
many members."""

import os
import statistics
import time
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from keyconnect_api.db.models import Device, Membership, User, WebSession

from .conftest import NOW, add_rows, ev
from .test_kpi_api import _account, get

T = datetime.fromtimestamp(NOW, UTC)


def ago(**kw) -> datetime:
    return T - timedelta(**kw)


def rows(body) -> list[tuple[str, int]]:
    return [(p["person"]["user_id"], p["requests"]) for p in body["people"]]


async def _web_session(sessions, user: str, at: datetime, kind: str = "web") -> None:
    async with sessions() as s, s.begin():
        s.add(
            WebSession(
                id_hash=f"{user}-{kind}-{at.timestamp()}",
                kind=kind,
                host="kc",
                user_id=user,
                token_blob=b"x",
                key_id="k1",
                csrf_hash="c",
                created_at=at,
                idle_expires_at=at + timedelta(hours=1),
                absolute_expires_at=at + timedelta(hours=8),
            )
        )


async def _device(sessions, user: str, at: datetime) -> None:
    async with sessions() as s, s.begin():
        s.add(Device(user_id=user, keycloak_session_id=f"sid-{user}-{at.timestamp()}", label="Desktop", created_at=at))


async def test_every_member_listed_with_zero_rows(api, sessions):
    await add_rows(sessions, [ev(ts=ago(minutes=5), cost_list_usd=1) for _ in range(10)])
    _, body = await get(api, "people", scope="group")
    assert rows(body) == [("ana", 10), ("ben", 0), ("cara", 0)]
    ben = body["people"][1]
    assert (ben["tokens"], ben["cost_usd"], ben["used_from_others_pct"], ben["own_accounts"]) == (0, 0, 0, 0)
    assert ben["person"]["name"] == "Ben"


async def test_group_without_requests_still_lists_members(api):
    _, body = await get(api, "people", scope="group", range="1h")
    assert rows(body) == [("ana", 0), ("ben", 0), ("cara", 0)]


async def test_sorted_by_usage_then_name(api, sessions):
    async with sessions() as s, s.begin():
        (await s.get(User, "ana")).display_name = "zed"  # the name, case-insensitive, not the id breaks ties
        (await s.get(User, "cara")).display_name = "Aaron"
    await add_rows(
        sessions,
        [ev(ts=ago(minutes=5), user_id=u, cost_list_usd=1) for u in ("ana", "ana", "ben", "ben")]
        + [ev(ts=ago(minutes=5), user_id="olga", group_id="g-data", cost_list_usd=9)],
    )
    _, body = await get(api, "people", scope="group")
    assert rows(body) == [("ben", 2), ("ana", 2), ("cara", 0)]
    await add_rows(sessions, [ev(ts=ago(minutes=5), user_id="ben", cost_list_usd=0)])  # more requests, same cost
    await add_rows(sessions, [ev(ts=ago(minutes=5), user_id="cara", cost_list_usd=0)])
    _, body = await get(api, "people", scope="group")
    assert rows(body) == [("ben", 3), ("ana", 2), ("cara", 1)]


async def test_zero_usage_member_counts_own_accounts(api, sessions):
    await _account(sessions, "cara", "g-platform")
    await _account(sessions, "cara", "g-platform")
    _, body = await get(api, "people", scope="group")
    cara = next(p for p in body["people"] if p["person"]["user_id"] == "cara")
    assert (cara["requests"], cara["own_accounts"]) == (0, 2)


async def test_last_sign_in_and_signed_in_flag(api, sessions):
    await _web_session(sessions, "ana", ago(days=2))
    await _web_session(sessions, "ana", ago(hours=3), kind="gate")
    await _device(sessions, "ben", ago(days=1))
    await _web_session(sessions, "ben", ago(days=4))
    _, body = await get(api, "people", scope="group")
    by = {p["person"]["user_id"]: p for p in body["people"]}
    assert by["ana"]["signed_in"] is True
    assert datetime.fromisoformat(by["ana"]["last_sign_in"]) == ago(hours=3)
    assert datetime.fromisoformat(by["ben"]["last_sign_in"]) == ago(days=1)
    assert (by["cara"]["signed_in"], by["cara"]["last_sign_in"]) == (False, None)


async def test_removed_member_disappears_history_stays(api, sessions):
    await add_rows(sessions, [ev(ts=ago(minutes=5), user_id="ben") for _ in range(4)] + [ev(ts=ago(minutes=5))])
    async with sessions() as s, s.begin():
        await s.execute(sa.delete(Membership).where(Membership.user_id == "ben"))
    _, body = await get(api, "people", scope="group")
    assert rows(body) == [("ana", 1), ("cara", 0)]
    _, ov = await get(api, "overview", scope="group")
    assert ov["requests"] == 5  # Ben's requests stay with the group they were made in


async def test_moved_member_listed_in_new_group_with_new_usage(api, sessions):
    await add_rows(sessions, [ev(ts=ago(days=3)) for _ in range(50)])
    await add_rows(sessions, [ev(ts=ago(days=1), group_id="g-data") for _ in range(10)])
    async with sessions() as s, s.begin():
        await s.execute(sa.update(Membership).where(Membership.user_id == "ana").values(group_id="g-data"))
    _, body = await get(api, "people", scope="group", range="7d")
    assert rows(body) == [("ben", 0), ("cara", 0)]
    api.as_("olga", "g-data")
    _, body = await get(api, "people", scope="group", range="7d")
    assert rows(body) == [("ana", 10), ("dan", 0), ("olga", 0)]


async def test_disabled_member_not_listed(api, sessions):
    async with sessions() as s, s.begin():
        (await s.get(User, "cara")).status = "suspended"
    _, body = await get(api, "people", scope="group")
    assert [u for u, _ in rows(body)] == ["ana", "ben"]


async def test_admin_all_lists_every_member(api, sessions):
    await add_rows(sessions, [ev(ts=ago(minutes=1), user_id="olga", group_id="g-data")])
    api.as_("root", None, admin=True)
    _, body = await get(api, "people", scope="all")
    assert rows(body) == [("olga", 1), ("ana", 0), ("ben", 0), ("cara", 0), ("dan", 0)]
    _, body = await get(api, "people", scope="all", group_id="g-data")
    assert rows(body) == [("olga", 1), ("dan", 0)]
    _, body = await get(api, "people", scope="group")  # admin without a group
    assert body["meta"]["no_group"] is True and body["people"] == []


async def test_latency_with_many_members(api, sessions):
    """2,000 members in one group, 40,000 requests spread over 500 of them, sign-ins for half: p95 < 500 ms."""
    members = [f"m{i:04d}" for i in range(2000)]
    async with sessions() as s, s.begin():
        await s.execute(
            sa.insert(User),
            [
                {"id": u, "username": u, "display_name": u.upper()}
                for u in members
            ],
        )
        await s.execute(
            sa.insert(Membership), [{"user_id": u, "group_id": "g-platform", "kind": "home"} for u in members]
        )
        await s.execute(
            sa.insert(WebSession),
            [
                {
                    "id_hash": f"h-{u}",
                    "kind": "web",
                    "host": "kc",
                    "user_id": u,
                    "token_blob": b"x",
                    "key_id": "k1",
                    "csrf_hash": "c",
                    "idle_expires_at": T,
                    "absolute_expires_at": T,
                }
                for u in members[::2]
            ],
        )
    await add_rows(
        sessions,
        [ev(ts=ago(days=i % 29, minutes=5), user_id=members[i % 500], cost_list_usd=0.01) for i in range(40_000)],
    )
    durations = []
    for _ in range(10):
        t0 = time.perf_counter()
        st, body = await get(api, "people", scope="group", range="30d")
        durations.append(time.perf_counter() - t0)
        assert st == 200
    assert len(body["people"]) == 2003
    assert sum(p["requests"] for p in body["people"]) == 40_000
    assert body["people"][-1]["requests"] == 0
    if os.environ.get("KC_PERF"):  # wall-clock budget: shared CI runners are too noisy (KC_PERF=1 locally)
        assert statistics.quantiles(durations, n=20)[-1] < 0.5
