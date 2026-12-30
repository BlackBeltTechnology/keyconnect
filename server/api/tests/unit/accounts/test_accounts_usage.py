"""Usage of Z.ai, Kimi and Gemini plans (change shared-plans-and-litellm-1-116, D1 to D2; test-plan 1 to 4, 7, 10 to
12): request forms, the three body formats, readings of accounts without quota headers, first reading at connect,
token refreshed first."""

import json
from datetime import datetime

import pytest
from keyconnect_api.accounts import definitions, oauth, quota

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
