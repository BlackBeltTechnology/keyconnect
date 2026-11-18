"""App events outbox (`app_events`, served by `/api/app/events`). Frozen `emit` (docs/architecture.md s. 3).

`emit` inserts one row in the caller's transaction (no-op when `dedupe_key` was used before) and, after
the commit, publishes `Channel.APP_EVENTS` so open SSE streams of that user wake up. Rows are kept
`APP_EVENT_RETENTION_DAYS` days (`purge`); an older resume id gets `resync`.
"""

from datetime import datetime, timedelta
from typing import Any

from keyconnect_plugin.events import APP_EVENT_RETENTION_DAYS, AppEventType, Channel, publish_payload
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AppEventRow
from . import hooks, service


async def emit(
    session: AsyncSession,
    user_id: str,
    type: AppEventType,
    payload: dict[str, Any],
    dedupe_key: str | None = None,
) -> int | None:
    stmt = (
        insert(AppEventRow)
        .values(
            user_id=user_id,
            type=AppEventType(type).value,
            payload=payload,
            dedupe_key=dedupe_key,
            created_at=service.now_dt(),
        )
        .on_conflict_do_nothing(index_elements=[AppEventRow.dedupe_key])
        .returning(AppEventRow.id)
    )
    event_id = (await session.execute(stmt)).scalar_one_or_none()
    if event_id is not None:

        async def publish() -> None:
            await service.get().redis.publish(Channel.APP_EVENTS, publish_payload(user_id=user_id, event_id=event_id))

        hooks.after_commit(session, publish, key=("appevents", user_id))
    return event_id


async def since(session: AsyncSession, user_id: str, after_id: int, limit: int = 500) -> list[AppEventRow]:
    q = (
        select(AppEventRow)
        .where(AppEventRow.user_id == user_id, AppEventRow.id > after_id)
        .order_by(AppEventRow.id)
        .limit(limit)
    )
    return list((await session.execute(q)).scalars())


async def resync_needed(session: AsyncSession, after_id: int) -> bool:
    """True when events after `after_id` may have been purged: the oldest kept id is past `after_id + 1`."""
    if after_id <= 0:
        return False
    oldest = (await session.execute(select(func.min(AppEventRow.id)))).scalar_one_or_none()
    return oldest is not None and oldest > after_id + 1


async def latest_id(session: AsyncSession) -> int:
    return int((await session.execute(select(func.coalesce(func.max(AppEventRow.id), 0)))).scalar_one())


async def purge(session: AsyncSession, now: datetime) -> int:
    cut = now - timedelta(days=APP_EVENT_RETENTION_DAYS)
    res = await session.execute(delete(AppEventRow).where(AppEventRow.created_at < cut))
    return int(res.rowcount or 0)  # type: ignore[attr-defined]
