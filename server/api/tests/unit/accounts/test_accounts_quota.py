"""Quota snapshots in keyconnect-api (quota "Window snapshots from headers and usage endpoints", "Usage
endpoints polled every 15 minutes"; tasks 7.1, 7.101): usage-endpoint formats, active poll, persisted snapshots,
15-minute polling of every active account (jittered; waited-for ones at once)."""

import uuid
from datetime import UTC, datetime

from keyconnect_api.accounts import quota
from keyconnect_api.db.models import Account, QuotaSnapshot
from keyconnect_plugin.ledger import keys
from keyconnect_plugin.quota_headers import WindowReading

from .test_accounts_logins import connect

NOW_MS = 1_800_000_000_000
CLAUDE_USAGE = {
    "five_hour": {"utilization": 52.0, "resets_at": "2027-01-15T10:00:00+00:00"},
    "seven_day": {"utilization": 62.0, "resets_at": "2027-01-20T00:00:00Z"},
    "seven_day_opus": {"utilization": 0.0, "resets_at": None},
    "seven_day_oauth_apps": None,
}


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


# ---------------------------------------------------------------- usage formats (pure)
def test_claude_usage_endpoint_windows():
    assert quota.parse_usage("anthropic", CLAUDE_USAGE, NOW_MS) == [
        WindowReading("5h", 52.0, _ms("2027-01-15T10:00:00+00:00"), 18_000),
        WindowReading("7d", 62.0, _ms("2027-01-20T00:00:00+00:00"), 604_800),
    ]


def test_chatgpt_wham_usage_windows():
    body = {
        "plan_type": "plus",
        "rate_limit": {
            "primary_window": {"used_percent": 4, "limit_window_seconds": 18000, "reset_after_seconds": 600},
            "secondary_window": {"used_percent": 30.5, "limit_window_seconds": 604800, "reset_at": 1_800_100_000},
        },
    }
    assert quota.parse_usage("wham", body, NOW_MS) == [
        WindowReading("5h", 4.0, NOW_MS + 600_000, 18_000),
        WindowReading("7d", 30.5, 1_800_100_000_000, 604_800),
    ]


def test_copilot_monthly_window_long_reset():
    body = {
        "quota_reset_date": "2027-01-24",
        "quota_snapshots": {
            "premium_interactions": {
                "entitlement": 300,
                "remaining": 225,
                "percent_remaining": 75.0,
                "unlimited": False,
            },
            "chat": {"unlimited": True, "percent_remaining": 100},
        },
    }
    (r,) = quota.parse_usage("copilot", body, NOW_MS)
    assert r == WindowReading("1mo", 25.0, _ms("2027-01-24T00:00:00+00:00"), 30 * 86400)


def test_malformed_usage_bodies_give_no_reading():
    assert quota.parse_usage("anthropic", {"five_hour": {"utilization": "abc", "resets_at": "x"}}, NOW_MS) == []
    assert quota.parse_usage("anthropic", {"five_hour": "nope"}, NOW_MS) == []
    assert quota.parse_usage("wham", {"rate_limit": None}, NOW_MS) == []
    assert (
        quota.parse_usage("copilot", {"quota_snapshots": {"premium_interactions": {"unlimited": True}}}, NOW_MS) == []
    )
    assert quota.parse_usage("copilot", {"quota_reset_date": "bad", "quota_snapshots": []}, NOW_MS) == []
    assert quota.parse_usage(None, CLAUDE_USAGE, NOW_MS) == []


# ---------------------------------------------------------------- persisted snapshots
async def _claude(deps, fake, sharing=True):
    """A connected Claude account nobody has polled yet (the first reading at connect: `test_accounts_usage.py`)."""
    _, done = await connect(deps, fake, user="ben", account="acct-q")
    await deps.redis.delete(keys.api_job_lock(job=f"quotapoll:{done.account_id}"))
    fake.calls.clear()
    async with deps.sessions() as s, s.begin():
        a = await s.get(Account, done.account_id)
        a.sharing_enabled = sharing
    return done.account_id


async def _snaps(deps, aid) -> dict[str, tuple[float, str, float]]:
    async with deps.sessions() as s:
        rows = (await s.execute(QuotaSnapshot.__table__.select().where(QuotaSnapshot.account_id == aid))).all()
    return {r.window: (r.used_pct, r.source, r.observed_at.timestamp()) for r in rows}


async def test_record_writes_db_and_redis_kc(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    reading = WindowReading("5h", 52.0, int(clock.t * 1000) + 3_600_000, 18_000)
    await quota.record(deps, aid, [reading], "header")
    assert await _snaps(deps, aid) == {"5h": (52.0, "header", clock.t)}
    w = await deps.redis.hgetall(keys.window(account_id=str(aid), window="5h"))
    assert float(w["used_pct"]) == 52.0 and w["source"] == "header" and int(w["observed_ms"]) == int(clock.t * 1000)
    clock.advance(60)
    await quota.record(deps, aid, [WindowReading("5h", 55.0, reading.reset_ms, 18_000)], "endpoint")
    assert await _snaps(deps, aid) == {"5h": (55.0, "endpoint", clock.t)}


async def test_poll_reads_usage_endpoint_with_bearer(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    fake_oauth.script("usage", (200, CLAUDE_USAGE))
    assert await quota.poll(deps, aid) is True
    (call,) = [c for c in fake_oauth.calls if c["kind"] == "usage"]
    assert call["auth"].startswith("Bearer sk-ant-oat01-")
    snaps = await _snaps(deps, aid)
    assert snaps["5h"][:2] == (52.0, "endpoint") and snaps["7d"][:2] == (62.0, "endpoint")


async def test_failed_poll_leaves_snapshot_unchanged(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    fake_oauth.script("usage", (200, CLAUDE_USAGE))
    await quota.poll(deps, aid)
    before = await _snaps(deps, aid)
    clock.advance(60)
    fake_oauth.script("usage", (500, {"error": "boom"}), (0, {}), (200, {"five_hour": {"utilization": "abc"}}))
    for _ in range(3):
        assert await quota.poll(deps, aid) is False
    assert await _snaps(deps, aid) == before


async def test_usage_429_waits_for_retry_after_before_the_next_poll(deps, fake_oauth, clock, caplog):
    """Staging, Nov 2026: Anthropic's usage endpoint answered 429 with Retry-After 3589 s; polling again every 15
    min kept the account "Usage unknown" for 25 h. The next poll waits for Retry-After; the failure is a warning."""
    aid = await _claude(deps, fake_oauth)
    fake_oauth.script("usage", (429, {"error": {"type": "rate_limit_error"}}, {"retry-after": "3600"}))
    assert await quota.poll_due(deps) == [aid]
    assert any(r.levelname == "WARNING" and "429" in r.getMessage() for r in caplog.records)
    clock.advance(15 * 60)
    assert await quota.poll_due(deps) == []  # still inside Retry-After
    clock.advance(3600 - 15 * 60)
    fake_oauth.script("usage", (200, CLAUDE_USAGE))
    assert await quota.poll_due(deps) == [aid]
    assert (await _snaps(deps, aid))["5h"][:2] == (52.0, "endpoint")


# ---------------------------------------------------------------- idle polling
async def test_unknown_usage_on_shared_account_polled_every_15_min(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    fake_oauth.script("usage", *[(500, {})] * 5)
    assert await quota.poll_due(deps) == [aid]  # no snapshot yet: unknown
    assert await quota.poll_due(deps) == []
    clock.advance(15 * 60 - 1)
    assert await quota.poll_due(deps) == []
    clock.advance(1)
    assert await quota.poll_due(deps) == [aid]


def test_7_101_poll_rules():
    """Pure: waited-for accounts when the 15 min allow; idle ones 15 min plus their jitter (test-plan E4301)."""
    t, j = NOW_MS, 120
    assert quota.poll_wanted(None, t, waited=True, jitter_s=j)  # never polled, someone waits: now
    assert not quota.poll_wanted(None, t, waited=False, jitter_s=j)  # first look at an idle one: after its jitter
    assert not quota.poll_wanted(t + 1, t, waited=True, jitter_s=j)  # 15 min since the last poll not over
    assert quota.poll_wanted(t, t, waited=True, jitter_s=j)
    assert not quota.poll_wanted(t, t + j * 1000 - 1, waited=False, jitter_s=j)
    assert quota.poll_wanted(t, t + j * 1000, waited=False, jitter_s=j)


def test_7_101_jitter_stable_spread_and_bounded():
    ids = [uuid.UUID(int=i * 7919) for i in range(200)]
    js = [quota.poll_jitter_s(a) for a in ids]
    assert all(0 <= j < quota.POLL_JITTER_S for j in js)
    assert js == [quota.poll_jitter_s(a) for a in ids]  # same account, same slot (every replica agrees)
    assert len({j // 30 for j in js}) == quota.POLL_JITTER_S // 30  # every 30 s slot of the 5 min is used


async def test_7_101_idle_account_polled_every_15_min_plus_jitter(deps, fake_oauth, clock):
    """Fresh snapshot, sharing off: still polled (test-plan E4302); never twice within 15 min."""
    aid = await _claude(deps, fake_oauth, sharing=False)
    jitter = quota.poll_jitter_s(aid)
    fake_oauth.script("usage", *[(200, CLAUDE_USAGE)] * 5)
    assert await quota.poll_due(deps) == []  # first look: due after the jitter
    if jitter:
        clock.advance(jitter - 1)
        assert await quota.poll_due(deps) == []
        clock.advance(1)
    assert await quota.poll_due(deps) == [aid]
    assert (await _snaps(deps, aid))["5h"][:2] == (52.0, "endpoint")
    clock.advance(15 * 60 + jitter - 1)
    assert await quota.poll_due(deps) == []
    clock.advance(1)
    assert await quota.poll_due(deps) == [aid]
    assert fake_oauth.count("usage") == 2


async def test_7_101_waiting_path_keeps_its_pace_and_the_15_min_floor(deps, fake_oauth, clock):
    """An idle account polled by the schedule that then turns waited-for is polled again only 15 min after that
    poll, without jitter (test-plan E4303)."""
    aid = await _claude(deps, fake_oauth, sharing=False)
    now_ms = int(clock.t * 1000)
    fresh = [WindowReading("5h", 10, now_ms + 1, 18_000), WindowReading("7d", 10, now_ms + 1, 604_800)]
    await quota.record(deps, aid, fresh, "header")
    fake_oauth.script("usage", *[(500, {})] * 5)  # snapshots stay as they were
    await quota.poll_due(deps)
    clock.advance(quota.POLL_JITTER_S)
    assert await quota.poll_due(deps) == [aid]
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, aid)).sharing_enabled = True
    clock.advance(2 * 3600 + 1 - quota.POLL_JITTER_S)  # 5h snapshot now stale: someone waits
    assert await quota.poll_due(deps) == [aid]
    clock.advance(15 * 60 - 1)
    assert await quota.poll_due(deps) == []
    clock.advance(1)
    assert await quota.poll_due(deps) == [aid]  # no jitter while someone waits


async def test_7_101_account_needing_login_not_polled(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, aid)).status = "needs_login"
    for _ in range(3):
        assert await quota.poll_due(deps) == []
        clock.advance(20 * 60)
    assert fake_oauth.count("usage") == 0


async def test_7_101_poll_is_not_use(deps, fake_oauth, clock):
    """A poll touches neither `kc:active` (refresh timing: an idle token stays idle) nor `request_events` (KPIs)."""
    from keyconnect_api.db.models import RequestEventRow
    from sqlalchemy import func, select

    aid = await _claude(deps, fake_oauth)
    fake_oauth.script("usage", (200, CLAUDE_USAGE))
    assert await quota.poll_due(deps) == [aid]
    assert await deps.redis.zcard(keys.active(account_id=str(aid))) == 0
    async with deps.sessions() as s:
        assert await s.scalar(select(func.count()).select_from(RequestEventRow)) == 0


async def test_provider_without_usage_endpoint_not_polled(deps, clock):
    from keyconnect_api.accounts import logins

    a = await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-123"}, 50, None)
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, a.id)).sharing_enabled = True
    assert await quota.poll_due(deps) == []


def test_window_freshness_bound():
    now = datetime(2027, 1, 1, 12, tzinfo=UTC).timestamp()
    assert quota.stale("5h", now - 2 * 3600 - 600, now)  # 2 h 10 min > min(10 h, 2 h)
    assert not quota.stale("5h", now - 3600, now)
    assert quota.stale("1mo", now - 3 * 3600, now)
    assert quota.stale("45m", now - 95 * 60, now) and not quota.stale("45m", now - 85 * 60, now)


# ---------------------------------------------------------------- mirror: header kind for the success hook
async def test_mirror_writes_quota_headers_kind(deps, fake_oauth):
    from keyconnect_api.accounts import logins

    aid = await _claude(deps, fake_oauth)
    assert await deps.redis.hget(keys.account(account_id=str(aid)), "quota_headers") == "anthropic_unified"
    k = await logins.connect_api_key(deps, "ben", "g-platform", "zai_glm", {"api_key": "zai-key-456"}, None, None)
    assert await deps.redis.hget(keys.account(account_id=str(k.id)), "quota_headers") is None  # none = absent


async def test_quota_headers_follow_the_active_db_definition(deps, fake_oauth):
    from keyconnect_api.accounts import definitions, store
    from keyconnect_api.db.models import ProviderDefinition

    aid = await _claude(deps, fake_oauth)
    body = definitions.shipped()["claude"].model_dump(by_alias=True, mode="json")
    body["version"], body["quota"]["headers"] = 99, "codex"
    async with deps.sessions() as s, s.begin():
        s.add(ProviderDefinition(id="claude", version=99, family="anthropic", definition=body))
    async with deps.sessions() as s, s.begin():
        await definitions.active(s, "claude")
        a = await s.get(Account, aid)
        await store.mirror(deps.redis, a, None)
    assert await deps.redis.hget(keys.account(account_id=str(aid)), "quota_headers") == "codex"


# ---------------------------------------------------------------- usage known <-> unknown (7.57 server half)
async def test_usage_flip_tells_owner_and_group_once_per_transition(deps, fake_oauth, clock, monkeypatch):
    # F208: Ben's row (and Priya's "Ask Ben") follow the snapshot crossing the 2 h bound and a fresh one arriving,
    # with no reload: one `account.changed` per transition to Ben and Priya (same group), none to Ana (other group)
    from keyconnect_api.identity import tenancy

    sent: list[tuple[str, str, dict]] = []

    async def fake_notify(session, user_id, type_, payload, dedupe_key=None):
        sent.append((user_id, str(type_), payload))

    monkeypatch.setattr(tenancy, "notify", fake_notify)
    aid = await _claude(deps, fake_oauth)
    now_ms = int(clock.t * 1000)
    await quota.record(deps, aid, [WindowReading("5h", 40, now_ms + 3_600_000, 18_000)], "header")
    assert await quota.usage_flips(deps) == []  # first look: nothing changed for a view already open
    clock.advance(2 * 3600 - 1)
    assert await quota.usage_flips(deps) == []
    clock.advance(2)  # snapshot older than min(2 x 5 h, 2 h): unknown
    assert await quota.usage_flips(deps) == [aid]
    assert sorted((u, t) for u, t, _ in sent) == [("ben", "account.changed"), ("priya", "account.changed")]
    assert sent[0][2] == {"account_id": str(aid), "status": "active", "usage_known": False}
    sent.clear()
    assert await quota.usage_flips(deps) == [] and sent == []  # once per transition
    now_ms = int(clock.t * 1000)
    await quota.record(deps, aid, [WindowReading("5h", 45, now_ms + 3_600_000, 18_000)], "header")
    assert await quota.usage_flips(deps) == [aid]
    assert {u for u, _, _ in sent} == {"ben", "priya"} and sent[0][2]["usage_known"] is True
