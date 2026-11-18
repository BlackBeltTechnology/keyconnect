"""Work that must run only after the caller's transaction commits (pub/sub wake-ups, redis-kc mirror).

`after_commit(session, fn)` queues an async callable on the session; a commit starts it as a task, a
rollback drops it. `settle(session)` awaits the tasks started by that session's commits (routes call it
so their answer is sent once the mirror is written); `drain()` awaits every pending task (tests).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

log = logging.getLogger("keyconnect.sharing")
Job = Callable[[], Awaitable[None]]
_QUEUED = "kc_after_commit"
_STARTED = "kc_after_commit_tasks"
_pending: set[asyncio.Task[None]] = set()


def after_commit(session: AsyncSession | Session, fn: Job, key: Any = None) -> bool:
    """Queue `fn`; with `key`, a second call with the same key in the same transaction is dropped (False)."""
    sync = session.sync_session if isinstance(session, AsyncSession) else session
    queued: dict[Any, Job] = sync.info.setdefault(_QUEUED, {})
    k = key if key is not None else object()
    if k in queued:
        return False
    queued[k] = fn
    return True


async def _run(fn: Job) -> None:
    try:
        await fn()
    except Exception:
        log.exception("after-commit job failed")


@event.listens_for(Session, "after_commit")
def _fire(sync: Session) -> None:
    queued: dict[Any, Job] = sync.info.pop(_QUEUED, {})
    if not queued:
        return
    loop = asyncio.get_running_loop()
    started: list[asyncio.Task[None]] = sync.info.setdefault(_STARTED, [])
    for fn in queued.values():
        t = loop.create_task(_run(fn))
        _pending.add(t)
        t.add_done_callback(_pending.discard)
        started.append(t)


@event.listens_for(Session, "after_rollback")
def _drop(sync: Session) -> None:
    sync.info.pop(_QUEUED, None)


async def settle(session: AsyncSession) -> None:
    started: list[asyncio.Task[None]] = session.sync_session.info.pop(_STARTED, [])
    if started:
        await asyncio.gather(*started)


async def drain() -> None:
    while _pending:
        await asyncio.gather(*list(_pending))
