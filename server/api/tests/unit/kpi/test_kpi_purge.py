"""90-day retention (task 9.4 at L1) and the one-replica job lock."""

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from keyconnect_api.db.models import RequestEventRow, RequestRollup
from keyconnect_api.kpi import purge, service

from .conftest import add_rows, ev

NOW = datetime(2027, 3, 10, 12, 0, tzinfo=UTC)


async def test_rows_past_90_days_removed(sessions):
    await add_rows(
        sessions,
        [
            ev("young", NOW - timedelta(days=89, hours=23)),
            ev("old", NOW - timedelta(days=91)),
            ev("edge", NOW - timedelta(days=90, seconds=1)),
        ],
    )
    assert await purge.purge(sessions, NOW) == 2
    async with sessions() as s:
        assert (await s.scalars(sa.select(RequestEventRow.request_id))).all() == ["young"]
        # rollup buckets older than the retention (plus one daily bucket) go too; the young row's stay
        assert min((await s.scalars(sa.select(RequestRollup.t))).all()) >= NOW - timedelta(days=91)
        assert (await s.scalar(sa.select(sa.func.sum(RequestRollup.requests)))) == 2  # hourly + daily of "young"


async def test_job_lock_runs_on_one_replica(redis):
    ran: list[int] = []

    async def run() -> None:
        ran.append(1)

    assert await service.locked(redis, "kpi-purge", 60, run) is True
    assert await service.locked(redis, "kpi-purge", 60, run) is False
    assert ran == [1]
