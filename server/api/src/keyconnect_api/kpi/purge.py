"""90-day retention of `request_events` (usage-kpis "Rows older than 90 days removed")."""

from datetime import datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import RequestEventRow

RETENTION = timedelta(days=90)


async def purge(sessions: async_sessionmaker[AsyncSession], now: datetime) -> int:
    """Delete rows whose request started more than 90 days before `now`; returns the count."""
    async with sessions() as s, s.begin():
        res = await s.execute(delete(RequestEventRow).where(RequestEventRow.ts < now - RETENTION))
    return int(res.rowcount or 0)  # type: ignore[attr-defined]
