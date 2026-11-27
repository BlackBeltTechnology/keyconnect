"""Sharing sweeper (one tick a minute on every replica; row locks make ticks idempotent): expired asks,
gifts past their duration, 14-day app event purge, gift almost gone, running low (`low.check`), then a full
redis-kc re-mirror of sharing state."""

import asyncio
import logging

from . import asks, gifts, low, mirror, notify, service

log = logging.getLogger("keyconnect.sharing")


async def tick() -> dict[str, int]:
    d = service.get()
    now = d.now_dt()
    async with d.sessions() as s:
        out = {
            "asks_expired": await asks.expire_due(s, now),
            "gifts_ended": await gifts.expire_due(s, now),
            "events_purged": await notify.purge(s, now),
            "almost_gone": await gifts.check_almost_gone(s, now),
            "running_low": await low.check(s, d.redis, int(d.clock() * 1000)),
        }
        await s.commit()
    return out


async def remirror_all() -> int:
    async with service.get().sessions() as s:
        return await mirror.everything(s)


async def run_forever(interval_s: float) -> None:
    while True:
        await asyncio.sleep(interval_s)
        try:
            out = await tick()
            if any(out.values()):
                log.info("sharing sweep: %s", out)
            await remirror_all()
        except Exception:
            log.exception("sharing sweep failed")
