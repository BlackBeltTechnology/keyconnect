"""Model insight: daily fetch and cache, explicit id map, failures keep the cache (tasks 9.2, 9.27, 9.28, 9.49, 9.50
at L1 with a fake Artificial Analysis behind the real outbound guard)."""

import asyncio
import functools
import uuid

import httpx
import pytest
from keyconnect_api import outbound
from keyconnect_api.db.models import Account
from keyconnect_api.kpi import insight

HOUR_MS = 3_600_000
T0 = 1_800_000_000_000
MAP = {"claude-sonnet-4-5": "anthropic/claude-sonnet-4-5", "gpt-5-1": "openai/gpt-5.1"}


def aa_payload(index: float = 63) -> dict:
    def m(slug, idx):
        return {
            "id": uuid.uuid4().hex,
            "slug": slug,
            "name": slug,
            "evaluations": {"artificial_analysis_intelligence_index": idx},
            "median_output_tokens_per_second": 71.5,
            "median_time_to_first_token_seconds": 1.9,
            "pricing": {"price_1m_input_tokens": 3, "price_1m_output_tokens": 15},
        }

    return {
        "status": 200,
        "data": [m("claude-sonnet-4-5", index), m("claude-sonnet-4-5-thinking", 70), m("gpt-5-1", 68)],
    }


class FakeAA:
    """Fake Artificial Analysis behind `outbound.fetch` (resolver -> public address, mock transport)."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.mode = "ok"
        self.index = 63.0

    async def handler(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        if self.mode == "hang":
            await asyncio.sleep(60)
        if self.mode == "redirect":
            return httpx.Response(302, headers={"location": "https://evil.example/x"})
        if self.mode == "500":
            return httpx.Response(500, json={"error": "x"})
        return httpx.Response(200, json=aa_payload(self.index))

    @property
    def fetch(self):
        async def resolve(host: str) -> list[str]:
            return ["93.184.216.34"]

        return functools.partial(outbound.fetch, resolver=resolve, transport=httpx.MockTransport(self.handler))


@pytest.fixture
def aa() -> FakeAA:
    return FakeAA()


async def run(sessions, aa: FakeAA, now_ms: int) -> bool:
    return await insight.run_once(sessions, now_ms, "aa-key", MAP, aa.fetch)


def test_build_map_never_guesses(caplog):
    got = insight.build_map(["claude-sonnet-4-5-thinking", "claude-sonnet-4-5"], MAP)
    assert got == {"claude-sonnet-4-5-thinking": None, "claude-sonnet-4-5": "anthropic/claude-sonnet-4-5"}
    assert "claude-sonnet-4-5-thinking" in caplog.text


async def test_fetched_at_most_once_a_day(sessions, aa):
    for step in range(72 * 6):  # every 10 min for 72 h
        await run(sessions, aa, T0 + step * HOUR_MS // 6)
    assert len(aa.calls) == 3
    req = aa.calls[0]
    assert (req.headers["host"], req.url.path, req.headers["x-api-key"]) == (
        "artificialanalysis.ai",
        "/api/v2/language/models",
        "aa-key",
    )


async def test_view_shows_mapped_usable_models_only(sessions, aa):
    assert await run(sessions, aa, T0)
    async with sessions() as s:
        got = await insight.view(s, {"anthropic/claude-sonnet-4-5"})
    assert got["attribution"] == "Data from Artificial Analysis"
    assert got["attribution_url"] == "https://artificialanalysis.ai"
    assert [(m["model"], m["intelligence_index"], m["median_ttft_s"]) for m in got["models"]] == [
        ("anthropic/claude-sonnet-4-5", 63, 1.9)
    ]


async def test_server_without_the_config_file_keeps_the_map(sessions, aa, tmp_path):
    assert insight.load_map(tmp_path / "none.yaml") is None
    assert await run(sessions, aa, T0)
    assert await insight.run_once(sessions, T0 + 24 * HOUR_MS, "aa-key", None, aa.fetch)
    async with sessions() as s:
        assert len((await insight.view(s, None))["models"]) == 2


@pytest.mark.parametrize("mode", ["500", "redirect", "hang"])
async def test_failure_keeps_cache_and_waits_an_hour(sessions, aa, mode, monkeypatch):
    monkeypatch.setattr(insight, "POLICY", outbound.Policy(insight.POLICY.hosts, insight.POLICY.max_bytes, 0.3))
    assert await run(sessions, aa, T0)
    aa.mode, aa.index = mode, 99
    t = T0 + 24 * HOUR_MS
    assert await run(sessions, aa, t) is False
    assert len(aa.calls) == 2  # redirect: the target host never contacted
    assert all(c.url.host == "93.184.216.34" for c in aa.calls)
    assert await run(sessions, aa, t + 59 * 60_000) is False and len(aa.calls) == 2
    async with sessions() as s:
        assert (await insight.view(s, None))["models"][0]["intelligence_index"] == 63
    aa.mode = "ok"
    assert await run(sessions, aa, t + HOUR_MS) is True and len(aa.calls) == 3
    async with sessions() as s:
        assert (await insight.view(s, None))["models"][0]["intelligence_index"] == 99


async def test_route_reads_cache_and_filters_by_group_models(api, sessions, aa):
    r = await api.get("/api/web/kpi/model-insight")
    assert r.status_code == 200 and r.json()["models"] == [] and r.json()["fetched_at"] is None
    assert await run(sessions, aa, T0)
    async with sessions() as s, s.begin():
        s.add(
            Account(
                owner_id="ben",
                group_id="g-platform",
                provider_id="claude",
                provider_version=1,
                family="anthropic",
                plan="subscription_window",
                label="Ben's Max",
                provider_account_id="ben-1",
                models=["anthropic/claude-sonnet-4-5"],
            )
        )
    body = (await api.get("/api/web/kpi/model-insight")).json()
    assert [m["model"] for m in body["models"]] == ["anthropic/claude-sonnet-4-5"]
    api.as_("olga", "g-data")
    assert (await api.get("/api/web/kpi/model-insight")).json()["models"] == []
    api.as_("root", None, admin=True)
    assert len((await api.get("/api/web/kpi/model-insight")).json()["models"]) == 2
    assert len(aa.calls) == 1  # client calls never fetch
