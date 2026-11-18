"""Daily cost cross-check (usage-kpis "KPI data sources"): LiteLLM's spend logs against `request_events`.

Once per UTC day (one replica, `kc:api:job:cost-cross-check`) the previous day's `SUM("spend")` of
`"LiteLLM_SpendLogs"` is read with the read-only role (`LITELLM_SPEND_DATABASE_URL`: CONNECT on the litellm
database, SELECT on that table only) and compared with the day's list-price cost in `request_events`. KPIs never
use it: the result is logged and kept in `settings` (`kpi.cost_cross_check`) for the admin Cost tab. No URL or an
unreachable database: status "skipped" (logged), tried again on the next check.
"""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import RequestEventRow, Setting

log = logging.getLogger("keyconnect.kpi.crosscheck")
STATE_KEY = "kpi.cost_cross_check"
TOLERANCE_USD = 0.01
TOLERANCE_SHARE = 0.01
SPEND_SQL = 'SELECT COALESCE(SUM("spend"), 0) FROM "LiteLLM_SpendLogs" WHERE "startTime" >= $1 AND "startTime" < $2'
ReadSpend = Callable[[str, datetime, datetime], Awaitable[float]]


async def read_litellm_spend(url: str, start: datetime, end: datetime) -> float:
    """LiteLLM's spend in [start, end) (UTC; Prisma stores timestamps without time zone)."""
    conn = await asyncpg.connect(url, timeout=10)
    try:
        value = await conn.fetchval(SPEND_SQL, start.replace(tzinfo=None), end.replace(tzinfo=None), timeout=30)
    finally:
        await conn.close()
    return float(value)


async def stored(s: AsyncSession) -> dict[str, Any] | None:
    row = await s.get(Setting, STATE_KEY)
    return dict(row.value) if row else None


async def run_once(
    sessions: async_sessionmaker[AsyncSession],
    now_s: float,
    url: str | None,
    read: ReadSpend = read_litellm_spend,
) -> dict[str, Any] | None:
    """Check the previous UTC day unless it was already checked; the stored result, or None when not due."""
    end = datetime.fromtimestamp(now_s, UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=1)
    day = start.date().isoformat()
    async with sessions() as s:
        prev = await stored(s)
        if prev and prev.get("day") == day and prev.get("status") != "skipped":
            return None
        kc_cost = await s.scalar(
            select(func.coalesce(func.sum(RequestEventRow.cost_list_usd), 0)).where(
                RequestEventRow.ts >= start, RequestEventRow.ts < end
            )
        )
    kc = round(float(kc_cost or 0), 6)
    out: dict[str, Any] = {
        "day": day,
        "checked_at": datetime.fromtimestamp(now_s, UTC).isoformat().replace("+00:00", "Z"),
        "status": "skipped",
        "reason": None,
        "keyconnect_usd": kc,
        "litellm_usd": None,
        "diff_usd": None,
    }
    if not url:
        out["reason"] = "LITELLM_SPEND_DATABASE_URL not set"
    else:
        try:
            litellm = round(await read(url, start, end), 6)
        except (OSError, TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError) as e:
            out["reason"] = f"LiteLLM database unreachable: {type(e).__name__}"
        else:
            diff = round(kc - litellm, 6)
            ok = abs(diff) <= max(TOLERANCE_USD, TOLERANCE_SHARE * max(kc, litellm))
            out.update(status="ok" if ok else "mismatch", litellm_usd=litellm, diff_usd=diff)
    if out["status"] == "skipped":
        log.warning("cost cross-check %s skipped: %s", day, out["reason"])
    elif out["status"] == "mismatch":
        log.warning("cost cross-check %s mismatch: keyconnect $%s, litellm $%s", day, kc, out["litellm_usd"])
    else:
        log.info("cost cross-check %s ok: keyconnect $%s, litellm $%s", day, kc, out["litellm_usd"])
    async with sessions() as s, s.begin():
        stmt = insert(Setting).values(key=STATE_KEY, value=out)
        await s.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"value": out}))
    return out
