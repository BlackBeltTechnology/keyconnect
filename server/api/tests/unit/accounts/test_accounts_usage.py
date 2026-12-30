"""Usage of Z.ai, Kimi and Gemini plans (change shared-plans-and-litellm-1-116, D1 to D2; test-plan 1 to 4, 7, 10 to
12): request forms, the three body formats, readings of accounts without quota headers, first reading at connect,
token refreshed first."""

import asyncio
import json
from datetime import datetime

import pytest
from keyconnect_api.accounts import definitions, logins, oauth, quota, runner, shared
from keyconnect_api.accounts.scope import Actor
from keyconnect_api.db.models import Account, AccountCredential, QuotaSnapshot
from keyconnect_plugin.ledger import keys
from keyconnect_plugin.ledger.ops import Ledger
from sqlalchemy import select

NOW_MS = 1_800_000_000_000
H = 3_600_000
DAY = 24 * H
RESET = "2027-01-15T10:00:00Z"  # 2 h after NOW_MS
RESET_MS = int(datetime.fromisoformat(RESET).timestamp() * 1000)


def zai(*limits, **top) -> dict:
    return {"code": 200, "msg": "ok", "success": True, "data": {"limits": list(limits), "level": "pro"}, **top}


def tokens(unit: int, number: int, percentage, **more) -> dict:
    return {"type": "TOKENS_LIMIT", "unit": unit, "number": number, "percentage": percentage, **more}


FIVE = tokens(3, 5, 7, nextResetTime=NOW_MS + H)
WEEK = tokens(6, 1, 53, nextResetTime=NOW_MS + DAY)
TOOLS = {"type": "TIME_LIMIT", "unit": 5, "number": 1, "percentage": 88, "nextResetTime": NOW_MS + DAY}
NO_PLAN = {"code": 500, "msg": "User does not have a coding plan", "success": False}


def windows(fmt: str, body) -> dict[str, tuple[float, int]]:
    return {w.window: (w.used_pct, w.reset_ms) for w in quota.parse_usage(fmt, body, NOW_MS)}


# ---------------------------------------------------------------- Z.ai (test-plan 1)
@pytest.mark.parametrize(
    ("body", "want", "complete"),
    [
        (zai(FIVE, WEEK, TOOLS), {"5h": (7, NOW_MS + H), "7d": (53, NOW_MS + DAY)}, True),
        (zai(FIVE, TOOLS), {"5h": (7, NOW_MS + H)}, True),
        (zai(TOOLS), {}, False),  # the tool limit is never a window
        (zai(tokens(3, 5, 7)), {"5h": (7, NOW_MS + 5 * H)}, True),  # no reset sent: a full window from now
        (zai(FIVE, success=False), {}, False),
        ({}, {}, False),  # HTML answers arrive as an empty body
        (NO_PLAN, {}, False),
        (zai(tokens(3, 5, 0)), {"5h": (0, NOW_MS + 5 * H)}, True),
        (zai(tokens(3, 5, 100)), {"5h": (100, NOW_MS + 5 * H)}, True),
        (zai(tokens(3, 5, 101)), {"5h": (100, NOW_MS + 5 * H)}, True),
        (zai(tokens(3, 5, "7")), {"5h": (7, NOW_MS + 5 * H)}, True),
        (zai(FIVE, tokens(6, 1, None)), {"5h": (7, NOW_MS + H)}, False),  # a row it can't read
        (zai(FIVE, tokens(9, 1, 5)), {"5h": (7, NOW_MS + H)}, False),
        (zai(FIVE, tokens([], 1, 5)), {"5h": (7, NOW_MS + H)}, False),
        (zai(tokens(3, 5, 7, nextResetTime=1e30)), {"5h": (7, NOW_MS + 5 * H)}, True),
        (zai(tokens(3, 5, 7, nextResetTime=NOW_MS - H)), {"5h": (7, NOW_MS + 5 * H)}, True),
        (zai(FIVE, "x"), {"5h": (7, NOW_MS + H)}, False),
        ({"success": True, "data": {"limits": "x"}}, {}, False),
        ({"success": True, "data": []}, {}, False),
    ],
)
def test_zai_usage(body, want, complete):
    assert windows("zai", body) == want
    assert quota.read_all("zai", body, NOW_MS)[1] is complete


# ---------------------------------------------------------------- Kimi (test-plan 2)
def kimi_row(duration, unit, **detail) -> dict:
    return {"window": {"duration": duration, "timeUnit": f"TIME_UNIT_{unit}"}, "detail": detail}


OLD = {
    "usage": {"limit": "200", "used": "50", "remaining": "150", "resetTime": RESET},
    "limits": [kimi_row(300, "MINUTE", limit="100", used="20", remaining="80", resetTime=RESET)],
}


@pytest.mark.parametrize(
    ("body", "want", "complete"),
    [
        (OLD, {"5h": (20, RESET_MS), "7d": (25, RESET_MS)}, True),
        (
            {
                "usages": {
                    "limit_5h": {"used_ratio": 0.07, "reset_time": RESET},
                    "limit_week": {"used_ratio": 0.5, "reset_time": RESET},
                    "limit_month_total": {"used_ratio": 1, "reset_time": RESET},
                }
            },
            {"5h": (7, RESET_MS), "7d": (50, RESET_MS), "1mo": (100, RESET_MS)},
            True,
        ),
        (  # the same window twice: the higher one, either way round
            {
                "limits": [kimi_row(5, "HOUR", limit=100, used=100, resetTime=RESET)],
                "usages": {"limit_5h": {"used_ratio": 0}},
            },
            {"5h": (100, RESET_MS)},
            True,
        ),
        (
            {**OLD, "usages": {"limit_5h": {"used_ratio": 0.9}}},
            {"5h": (90, NOW_MS + 5 * H), "7d": (25, RESET_MS)},
            True,
        ),
        ({"limits": [kimi_row(5, "HOUR", limit=100)]}, {"5h": (0, NOW_MS + 5 * H)}, True),  # a bare limit: nothing used
        ({"limits": [kimi_row(5, "HOUR", limit=100, remaining=30)]}, {"5h": (70, NOW_MS + 5 * H)}, True),
        ({**OLD, "limits": [kimi_row(5, "HOUR", limit=100, used="abc")]}, {"7d": (25, RESET_MS)}, False),
        ({**OLD, "limits": [kimi_row(5, "MOON", limit=100, used=1)]}, {"7d": (25, RESET_MS)}, False),
        ({**OLD, "limits": ["x", {"detail": 1}]}, {"7d": (25, RESET_MS)}, False),
        ({**OLD, "usages": {"limit_day": {"used_ratio": 0.1}}}, {"5h": (20, RESET_MS), "7d": (25, RESET_MS)}, False),
        ({"usage": {"limit": 0, "used": 0}}, {}, False),
        ({"limits": {}, "usage": "x", "usages": []}, {}, False),
        ({}, {}, False),
    ],
)
def test_kimi_usage(body, want, complete):
    assert windows("kimi", body) == want
    assert quota.read_all("kimi", body, NOW_MS)[1] is complete


# ---------------------------------------------------------------- Gemini (test-plan 3)
def buckets(*left) -> dict:
    return {"buckets": [{"modelId": f"m{i}", "remainingFraction": x, "resetTime": RESET} for i, x in enumerate(left)]}


@pytest.mark.parametrize(
    ("body", "want", "complete"),
    [
        (buckets(1), {"1d": (0, RESET_MS)}, True),
        (buckets(0.9, 0.2, 0.9), {"1d": (80, RESET_MS)}, True),
        (buckets(0.9, 0), {"1d": (100, RESET_MS)}, True),
        (buckets(0.9, "x"), {"1d": (10, RESET_MS)}, False),
        ({"buckets": [{"remainingFraction": 0.5}]}, {"1d": (50, NOW_MS + DAY)}, True),
        (buckets(), {}, False),
        ({}, {}, False),
        ({"buckets": 3}, {}, False),
    ],
)
def test_gemini_usage(body, want, complete):
    assert windows("gemini", body) == want
    assert quota.read_all("gemini", body, NOW_MS)[1] is complete


# ---------------------------------------------------------------- every subscription can be read (test-plan 12)
def test_every_subscription_has_a_usage_reading():
    without = [
        d.id
        for d in definitions.shipped().values()
        if d.plan.startswith("subscription") and not (d.quota.usage_url and d.quota.usage_format)
    ]
    assert without == []
    assert {i for i, d in definitions.shipped().items() if d.plan.startswith("subscription")} == set(
        definitions.V1_SUBSCRIPTIONS
    )


# ---------------------------------------------------------------- request forms
async def test_zai_is_asked_with_the_bare_key(deps, fake_oauth):
    fake_oauth.usage = {"quota/limit": zai(FIVE)}
    d = definitions.shipped()["zai_glm"]
    assert await quota.read_usage(deps, d, "zk-1") == zai(FIVE)
    (call,) = fake_oauth.calls
    assert (call["host"], call["path"], call["auth"]) == ("api.z.ai", "/api/monitor/usage/quota/limit", "zk-1")


async def test_kimi_is_asked_with_bearer(deps, fake_oauth):
    fake_oauth.usage = {"coding/v1/usages": OLD}
    assert await quota.read_usage(deps, definitions.shipped()["kimi"], "tok") == OLD
    (call,) = fake_oauth.calls
    assert (call["host"], call["path"], call["auth"]) == ("api.kimi.com", "/coding/v1/usages", "Bearer tok")


@pytest.mark.parametrize("project", ["proj-1", {"id": "proj-1"}])
async def test_gemini_is_asked_for_its_project(deps, fake_oauth, project):
    fake_oauth.usage = {"retrieveUserQuota": buckets(0.2)}
    fake_oauth.script("plan", (200, {"cloudaicompanionProject": project}))
    assert await quota.read_usage(deps, definitions.shipped()["gemini"], "tok") == buckets(0.2)
    load, call = fake_oauth.calls
    assert load["path"] == "/v1internal:loadCodeAssist" and load["body"]["metadata"]["pluginType"] == "GEMINI"
    assert (call["path"], call["body"]) == ("/v1internal:retrieveUserQuota", {"project": "proj-1"})
    assert {c["host"] for c in (load, call)} == {"cloudcode-pa.googleapis.com"}
    assert {c["auth"] for c in (load, call)} == {"Bearer tok"}


async def test_gemini_without_a_project_gives_no_reading(deps, fake_oauth):
    fake_oauth.usage = {"retrieveUserQuota": buckets(0.2)}
    fake_oauth.script("plan", (200, {"currentTier": {"id": "free-tier"}}), (200, {"cloudaicompanionProject": ""}))
    for _ in range(2):
        assert await quota.read_usage(deps, definitions.shipped()["gemini"], "tok") is None
    assert fake_oauth.count("usage") == 0


async def test_read_usage_tells_no_plan_from_other_answers(deps, fake_oauth, caplog, monkeypatch):
    d = definitions.shipped()["zai_glm"]
    answers = [
        ((200, NO_PLAN), True),
        ((500, NO_PLAN), True),  # the same body with the status it names
        ((200, zai(FIVE)), False),
        ((200, {"code": 500, "msg": "internal error", "success": False}), False),
        ((200, {"code": 1000, "msg": "no coding plan here: token invalid", "success": False}), False),
        ((401, {"error": "unauthorized"}), False),
    ]
    fake_oauth.script("usage", *[a for a, _ in answers])
    for a, want in answers:
        body = await quota.read_usage(deps, d, "zk-secret")
        assert body == a[1]
        assert quota.no_plan(d, body) is want, a
    assert not quota.no_plan(definitions.shipped()["kimi"], NO_PLAN)

    async def dropped(*_):
        raise oauth.ProviderError("retry", "transport")

    monkeypatch.setattr(deps.provider, "usage_answer", dropped)
    assert await quota.read_usage(deps, d, "zk-secret") is None and not quota.no_plan(d, None)
    assert "zk-secret" not in caplog.text and "coding plan" not in caplog.text


def test_usage_definitions_go_to_fixed_hosts():
    raw = json.loads((definitions.DIR / "gemini.json").read_text())
    raw["quota"]["usageProject"]["url"] = "http://evil.example/x"
    with pytest.raises(ValueError):
        definitions.parse(raw)


# ---------------------------------------------------------------- readings of an account (test-plan 3, 4, 7)
async def zai_account(deps, key="zk-1", **share) -> str:
    a = await logins.connect_api_key(deps, "ben", "g-platform", "zai_glm", {"api_key": key}, None, None)
    if share:
        async with deps.sessions() as s, s.begin():
            for k, v in share.items():
                setattr(await s.get(Account, a.id), k, v)
    return a.id


async def snaps(deps, aid) -> dict[str, float]:
    async with deps.sessions() as s:
        rows = (await s.execute(select(QuotaSnapshot).where(QuotaSnapshot.account_id == aid))).scalars()
        return {q.window: q.used_pct for q in rows}


async def in_redis(deps, aid) -> dict[str, float]:
    names = await deps.redis.smembers(keys.account_windows(account_id=str(aid)))
    got = {w: await deps.redis.hget(keys.window(account_id=str(aid), window=w), "used_pct") for w in names}
    return {w: float(v) for w, v in got.items()}


async def test_a_window_no_longer_listed_is_removed(deps, fake_oauth, clock):
    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 7), tokens(6, 1, 53))}
    aid = await zai_account(deps)
    assert await snaps(deps, aid) == await in_redis(deps, aid) == {"5h": 7, "7d": 53}
    clock.advance(3600)
    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 8), tokens(6, 1, "?"))}
    assert await quota.poll(deps, aid)
    assert await snaps(deps, aid) == await in_redis(deps, aid) == {"5h": 8, "7d": 53}  # it can't read the week: kept
    clock.advance(3600)
    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 9))}
    assert await quota.poll(deps, aid)
    assert await snaps(deps, aid) == await in_redis(deps, aid) == {"5h": 9}


async def test_an_unreadable_answer_changes_nothing_and_is_named_in_the_log(deps, fake_oauth, clock, caplog):
    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 7), tokens(6, 1, 53))}
    aid = await zai_account(deps, key="zk-secret")
    clock.advance(60)
    fake_oauth.usage = {"quota/limit": {"surprise": "body-text"}}
    assert not await quota.poll(deps, aid)
    assert await snaps(deps, aid) == await in_redis(deps, aid) == {"5h": 7, "7d": 53}
    (rec,) = [r for r in caplog.records if r.levelname == "WARNING" and "no readable" in r.getMessage()]
    assert str(aid) in rec.getMessage() and "zai_glm" in rec.getMessage()
    assert "body-text" not in caplog.text and "zk-secret" not in caplog.text


async def test_the_kept_reset_is_the_one_shown(deps, fake_oauth, clock):
    """Z.ai sends no reset: the first one stays until it passes, in redis-kc and in the snapshot."""
    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 7))}
    aid = await zai_account(deps)
    first = NOW_MS + 5 * H

    async def resets() -> set[int]:
        async with deps.sessions() as s:
            q = select(QuotaSnapshot.reset_at).where(QuotaSnapshot.account_id == aid)
            db = int((await s.execute(q)).scalar_one().timestamp() * 1000)
        return {db, int(await deps.redis.hget(keys.window(account_id=str(aid), window="5h"), "reset_ms"))}

    clock.advance(300)
    await quota.poll(deps, aid)
    assert await resets() == {first}
    clock.advance(5 * 3600)
    await quota.poll(deps, aid)
    assert await resets() == {first + 300_000 + 5 * H}


async def test_a_request_settled_while_the_provider_answers_keeps_its_estimate(deps, fake_oauth, clock, monkeypatch):
    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 7))}
    aid = str(await zai_account(deps))
    ask = deps.provider.usage

    async def slow(d, token):
        clock.advance(2)
        now = int(clock.t * 1000)
        await Ledger(deps.redis).settle("r", aid, "ben", "m", None, now, 0.5, 0, 10, 0, lane_field="own")
        clock.advance(2)
        return await ask(d, token)

    monkeypatch.setattr(deps.provider, "usage", slow)
    assert await quota.poll(deps, aid)
    assert await in_redis(deps, aid) == {"5h": 7.5}
    assert await snaps(deps, aid) == {"5h": 7}


# ---------------------------------------------------------------- first reading at connect (D2; test-plan 8, 9)
async def test_a_key_is_read_once_right_after_connect(deps, fake_oauth, clock):
    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 7))}
    aid = await zai_account(deps, sharing_enabled=True)
    assert await in_redis(deps, aid) == {"5h": 7}
    assert await quota.poll_due(deps) == [] and fake_oauth.count("usage") == 1  # the runner does not repeat it


async def test_browser_and_device_sign_ins_are_read_once_right_after_connect(deps, fake_oauth):
    fake_oauth.usage = {"retrieveUserQuota": buckets(0.2), "coding/v1/usages": OLD}
    fake_oauth.plans["g"] = {"cloudaicompanionProject": "p"}
    st = await logins.start(deps, "ben", "g-platform", "gemini")
    done = await logins.finish_redirect(deps, "ben", st.login_id, fake_oauth.approve(st.authorize_url, "g"))
    assert await in_redis(deps, done.account_id) == {"1d": 80}
    fake_oauth.access_prefix = "jwt"
    st = await logins.start(deps, "ben", "g-platform", "kimi")
    fake_oauth.device_approve(st.user_code, "k")
    assert await logins.poll_once(deps, st.login_id) is None
    aid = (await logins.status(deps, "ben", st.login_id)).account_id
    assert await in_redis(deps, aid) == {"5h": 20, "7d": 25}
    assert await quota.poll_due(deps) == [] and fake_oauth.count("usage") == 2


@pytest.mark.parametrize("fault", ["500", "slow", "bug"])
async def test_a_failed_first_reading_does_not_undo_the_connect(deps, fake_oauth, clock, monkeypatch, fault):
    if fault == "500":
        fake_oauth.script("usage", (500, {}))
    elif fault == "slow":
        monkeypatch.setattr(quota, "FIRST_READING_S", 0.05)
        fake_oauth.delay_s["usage"] = 5
    else:

        async def boom(*_):
            raise RuntimeError("x")

        monkeypatch.setattr(deps.provider, "usage", boom)
    aid = await zai_account(deps, shared_all=True, owner_id=None, group_id=None)
    monkeypatch.undo()
    fake_oauth.delay_s.clear()
    assert await in_redis(deps, aid) == {}
    clock.advance(15 * 60 - 1)
    assert await quota.poll_due(deps) == []
    clock.advance(1)
    assert await quota.poll_due(deps) == [aid]  # shared with all groups counts as waited for: no jitter


async def test_a_given_answer_is_the_first_reading(deps, fake_oauth):
    """The connect asks before it creates the account; the same answer is the first reading (D3)."""
    aid = await zai_account(deps)
    await deps.redis.delete(keys.api_job_lock(job=f"quotapoll:{aid}"))
    n = fake_oauth.count("usage")
    await quota.first_reading(deps, aid, zai(tokens(3, 5, 7)))
    assert await in_redis(deps, aid) == {"5h": 7} and fake_oauth.count("usage") == n


async def test_two_replicas_read_once(deps, fake_oauth, clock):
    aid = await zai_account(deps, sharing_enabled=True)
    clock.advance(3600)
    got = await asyncio.gather(*(quota._claim(deps, aid, True) for _ in range(5)))
    assert sum(got) == 1


# ---------------------------------------------------------------- token refreshed first (test-plan 10)
async def kimi_account(deps, fake_oauth):
    fake_oauth.access_prefix = "jwt"
    fake_oauth.expires_in = 3600
    st = await logins.start(deps, "ben", "g-platform", "kimi")
    fake_oauth.device_approve(st.user_code, "k")
    await logins.poll_once(deps, st.login_id)
    aid = (await logins.status(deps, "ben", st.login_id)).account_id
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, aid)).sharing_enabled = True
    return aid


async def test_an_expired_token_is_refreshed_before_the_reading(deps, fake_oauth, clock):
    aid = await kimi_account(deps, fake_oauth)
    clock.advance(10 * 3600)
    fake_oauth.usage = {"coding/v1/usages": OLD}
    fake_oauth.calls.clear()
    await runner.tick(deps)
    kinds = [c["kind"] for c in fake_oauth.calls if c["kind"] in ("refresh", "usage")]
    assert kinds == ["refresh", "usage"]
    async with deps.sessions() as s:
        cred = await s.get(AccountCredential, aid)
        token = deps.ring.open_json(cred.ciphertext, cred.key_id)["access"]
    assert [c["auth"] for c in fake_oauth.calls if c["kind"] == "usage"] == [f"Bearer {token}"]
    assert await in_redis(deps, aid) == {"5h": 20, "7d": 25}


@pytest.mark.parametrize("answer", [(500, {}), (400, {"error": "invalid_grant"})])
async def test_a_failed_refresh_reads_nothing(deps, fake_oauth, clock, caplog, answer):
    aid = await kimi_account(deps, fake_oauth)
    clock.advance(10 * 3600)
    fake_oauth.usage = {"coding/v1/usages": OLD}
    fake_oauth.calls.clear()
    fake_oauth.script("refresh", answer)
    assert await quota.poll(deps, aid) is False
    assert fake_oauth.count("refresh") == 1 and fake_oauth.count("usage") == 0
    assert any(r.levelname == "WARNING" and str(aid) in r.getMessage() for r in caplog.records)
    assert await quota.poll(deps, aid) is False  # the refresh's own retry time holds
    assert fake_oauth.count("refresh") == 1


# ---------------------------------------------------------------- shared with all groups (test-plan 11)
async def test_usage_flips_of_a_plan_for_all_groups(deps, fake_oauth, clock, monkeypatch):
    from keyconnect_api.identity import tenancy

    sent = []

    async def fake_notify(session, user_id, type_, payload, dedupe_key=None):
        sent.append((user_id, payload.get("usage_known")))

    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 7))}
    root = Actor("ben", is_admin=True)
    a = await logins.connect_api_key(deps, root, None, "zai_glm", {"api_key": "zk"}, None, None, shared_all=True)
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, a.id)).shared_caps = {"g-data": 0, "*": 30}  # the data group doesn't see it
        await s.flush()
        await shared.mirror_caps(s, deps.redis)
    monkeypatch.setattr(tenancy, "notify", fake_notify)
    assert await quota.usage_flips(deps) == [] == sent
    clock.advance(2 * 3600 + 1)
    assert await quota.usage_flips(deps) == [a.id]
    assert sorted(sent) == [("ben", False), ("priya", False)]
    assert await quota.usage_flips(deps) == []
    sent.clear()
    assert await quota.poll_due(deps) == [a.id]
    assert await quota.usage_flips(deps) == [a.id] and sorted(sent) == [("ben", True), ("priya", True)]


async def test_no_snapshot_is_unknown_usage(deps, fake_oauth):
    aid = await zai_account(deps, sharing_enabled=True)  # no usage endpoint
    assert await quota.usage_flips(deps) == []
    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 7))}
    await quota.poll(deps, aid)
    assert await quota.usage_flips(deps) == [aid]


# ---------------------------------------------------------------- caps on readings (test-plan 5, 6a at L1)
async def test_a_group_cap_holds_over_several_readings(deps, fake_oauth, clock):
    fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, 0))}
    aid = str(await zai_account(deps))
    ledger = Ledger(deps.redis)
    for i, used in enumerate((4, 7, 10)):
        clock.advance(300)
        now = int(clock.t * 1000)
        await ledger.settle(f"r{i}", aid, "ben", "m", None, now, 0.5, 0, 1000, 0, lane_field="shared:g-data")
        fake_oauth.usage = {"quota/limit": zai(tokens(3, 5, used))}
        await quota.poll(deps, aid)
    assert (await shared.group_window_pct(deps.redis, [aid]))[aid] == {"g-data": 10}
