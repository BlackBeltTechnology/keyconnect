"""Daily cost cross-check against LiteLLM's spend logs (tasks 9.1, 9.48 at L1): never feeds KPIs, skipped and
logged when the LiteLLM database is unreachable or not configured."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from keyconnect_api.db import sync_url
from keyconnect_api.db.models import Setting
from keyconnect_api.kpi import crosscheck

from .conftest import NOW, add_rows, ev

DAY = datetime.fromtimestamp(NOW, UTC).replace(hour=0, minute=0, second=0, microsecond=0)  # 2027-03-10
YESTERDAY = DAY - timedelta(days=1)
CLOSED = "postgresql://litellm_spend_ro:pw@127.0.0.1:1/litellm"


@pytest.fixture
def spend_url(pg_base_url):
    """A LiteLLM-shaped database with a few spend log rows (timestamps without time zone, as Prisma writes)."""
    db = f"ll_{uuid.uuid4().hex[:10]}"
    admin = sa.create_engine(sync_url(pg_base_url), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(sa.text(f"create database {db}"))
    admin.dispose()
    url = pg_base_url.rsplit("/", 1)[0] + f"/{db}"
    eng = sa.create_engine(sync_url(url))
    with eng.begin() as c:
        c.execute(
            sa.text(
                'create table "LiteLLM_SpendLogs" ("request_id" text primary key, "spend" double precision,'
                ' "startTime" timestamp(3) not null)'
            )
        )
        rows = [
            ("a", 1.25, YESTERDAY + timedelta(hours=1)),
            ("b", 0.75, YESTERDAY + timedelta(hours=23)),
            ("c", 9.0, DAY + timedelta(minutes=1)),
            ("d", 9.0, YESTERDAY - timedelta(seconds=1)),
        ]
        for rid, spend, t in rows:
            c.execute(
                sa.text('insert into "LiteLLM_SpendLogs" values (:r, :s, :t)'),
                {"r": rid, "s": spend, "t": t.replace(tzinfo=None)},
            )
    eng.dispose()
    return url


async def _yesterday_cost(sessions, *costs: str) -> None:
    rows = [ev(ts=YESTERDAY + timedelta(hours=i + 1), cost_list_usd=Decimal(c)) for i, c in enumerate(costs)]
    rows.append(ev(ts=DAY + timedelta(minutes=5), cost_list_usd=Decimal("50")))  # today: not compared yet
    await add_rows(sessions, rows)


async def _stored(sessions) -> dict:
    async with sessions() as s:
        row = await s.get(Setting, crosscheck.STATE_KEY)
        return dict(row.value) if row else {}


async def test_previous_utc_day_compared_and_stored(sessions, spend_url):
    await _yesterday_cost(sessions, "1.5", "0.5")
    out = await crosscheck.run_once(sessions, NOW, spend_url)
    assert out is not None
    assert out["day"] == "2027-03-09"
    assert (out["status"], out["litellm_usd"], out["keyconnect_usd"], out["diff_usd"]) == ("ok", 2.0, 2.0, 0.0)
    assert await _stored(sessions) == out
    # once per day: a second check the same day does not read again
    assert await crosscheck.run_once(sessions, NOW + 3600, spend_url) is None


async def test_mismatch_is_reported_and_logged(sessions, spend_url, caplog):
    await _yesterday_cost(sessions, "3")
    with caplog.at_level(logging.WARNING, "keyconnect.kpi.crosscheck"):
        out = await crosscheck.run_once(sessions, NOW, spend_url)
    assert out is not None and out["status"] == "mismatch" and out["diff_usd"] == 1.0  # keyconnect - litellm
    assert "mismatch" in caplog.text


@pytest.mark.parametrize("url", [None, CLOSED], ids=["no-url", "unreachable"])
async def test_skipped_and_logged_then_retried(sessions, url, caplog, spend_url):
    await _yesterday_cost(sessions, "2")
    with caplog.at_level(logging.WARNING, "keyconnect.kpi.crosscheck"):
        out = await crosscheck.run_once(sessions, NOW, url)
    assert out is not None
    assert (out["status"], out["litellm_usd"], out["keyconnect_usd"]) == ("skipped", None, 2.0)
    assert out["reason"]
    assert "skipped" in caplog.text
    # a skipped day is tried again on the next check
    again = await crosscheck.run_once(sessions, NOW + 3600, spend_url)
    assert again is not None and again["status"] == "ok"


async def test_cost_kpis_served_from_request_events_with_cross_check_skipped(api, sessions):
    """9.48 at L1: LiteLLM DB unreachable -> Overview, Cost, Accounts 200; the admin Cost tab reports 'skipped'."""
    await _yesterday_cost(sessions, "2")
    await crosscheck.run_once(sessions, NOW, CLOSED)
    api.as_("root", None, admin=True)
    for tab in ("overview", "cost", "accounts"):
        r = await api.get(f"/api/web/kpi/{tab}", params={"scope": "all", "range": "30d"})
        assert r.status_code == 200, tab
    body = (await api.get("/api/web/kpi/cost", params={"scope": "all", "range": "30d"})).json()
    assert body["cost_usd"] == 52.0
    assert body["cost_cross_check"]["status"] == "skipped"
    assert body["cost_cross_check"]["day"] == "2027-03-09"
    # members never see it; nor admins outside scope all
    api.as_("ana")
    assert (await api.get("/api/web/kpi/cost", params={"scope": "group"})).json()["cost_cross_check"] is None
