"""Request-stream consumer: `kc:stream:requests` -> `request_events` (usage-kpis, gateway-runtime 3.5).

At-least-once with an idempotent insert (`request_id` primary key, ON CONFLICT DO NOTHING): a batch is inserted
and committed, then acked. A crash between commit and ack redelivers the batch (own pending list first, then
other replicas' entries idle over `CLAIM_IDLE_MS` via XAUTOCLAIM), so the table never holds a duplicate. While
Postgres is down nothing is acked; the entries wait in the stream (24 h bound, trimmed by the producer).

Overflow: before each read, `GAP_LUA` atomically compares the entries trimmed from the stream head
(`entries-added - length`) with the group's `entries-read`; the difference is events trimmed before any
replica read them. It adds that to `kc:stream:requests:dropped` and moves the group past the gap (so a second
replica cannot count it again); the consumer then opens the `request_events_dropped` operator alert.
Unknown or newer-version messages are logged and acked (events.py reader rule).
"""

import asyncio
import logging
import socket
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin.events import CONSUMER_GROUP, REQUEST_STREAM, RequestEvent
from keyconnect_plugin.ledger import keys
from redis.exceptions import RedisError, ResponseError
from sqlalchemy import or_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import ApiKey, OperatorAlert, RequestEventRow

log = logging.getLogger("keyconnect.kpi.consumer")
BATCH = 500
BLOCK_MS = 5000
CLAIM_IDLE_MS = 60_000
RETRY_S = 1.0
USED_EVERY = timedelta(minutes=1)  # "Last used" of an API key: at most one write per key in this time
DROPPED_KEY = keys.request_stream_dropped()
INCIDENT = "request_events_dropped"

# KEYS[1] stream, KEYS[2] dropped counter; ARGV[1] group. Returns the events newly counted as dropped.
GAP_LUA = """
local function field(arr, name)
  for i = 1, #arr, 2 do if arr[i] == name then return arr[i + 1] end end
  return nil
end
local ok, info = pcall(redis.call, 'XINFO', 'STREAM', KEYS[1])
if not ok then return 0 end
local added = tonumber(field(info, 'entries-added'))
local length = tonumber(field(info, 'length'))
local trimmed = added - length
local groups = redis.call('XINFO', 'GROUPS', KEYS[1])
for _, g in ipairs(groups) do
  if field(g, 'name') == ARGV[1] then
    local read = field(g, 'entries-read')
    if not read and field(g, 'last-delivered-id') == '0-0' then read = 0 end  -- never read yet
    if not read then return 0 end
    local gap = trimmed - tonumber(read)
    if gap <= 0 then return 0 end
    local target
    if length == 0 then
      target = field(info, 'last-generated-id')
    else
      local first = redis.call('XRANGE', KEYS[1], '-', '+', 'COUNT', 1)[1][1]
      local dash = string.find(first, '-', 1, true)
      local ms = tonumber(string.sub(first, 1, dash - 1))
      local seq = tonumber(string.sub(first, dash + 1))
      if seq > 0 then target = string.format('%d-%d', ms, seq - 1)
      else target = string.format('%d-18446744073709551615', ms - 1) end
    end
    redis.call('XGROUP', 'SETID', KEYS[1], ARGV[1], target, 'ENTRIESREAD', trimmed)
    redis.call('INCRBY', KEYS[2], gap)
    return gap
  end
end
return 0
"""

Entry = tuple[str, dict[str, str]]


def _uuid(v: str | None) -> uuid.UUID | None:
    """Account and gift ids are UUIDs; a malformed one is recorded as unknown rather than dropping the event."""
    if not v:
        return None
    try:
        return uuid.UUID(v)
    except ValueError:
        log.warning("request event with a non-UUID id %r recorded without it", v)
        return None


def to_row(ev: RequestEvent) -> dict[str, Any]:
    return {
        "request_id": ev.request_id,
        "ts": datetime.fromtimestamp(ev.ts_ms / 1000, UTC),
        "user_id": ev.user_id,
        "group_id": ev.group_id,
        "account_id": _uuid(ev.account_id),
        "source": ev.source.value,
        "gift_id": _uuid(ev.gift_id),
        "gift_giver_id": ev.gift_giver_id,
        "model": ev.model,
        "provider_family": ev.provider_family,
        "dialect": ev.dialect.value,
        "streamed": ev.streamed,
        "status_class": ev.status_class.value,
        "origin": ev.origin.value,
        "http_status": ev.http_status,
        "error_type": ev.error_type,
        "input_tokens": ev.input_tokens,
        "output_tokens": ev.output_tokens,
        "cache_read_tokens": ev.cache_read_tokens,
        "cost_list_usd": ev.cost_list_usd,
        "cost_actual_usd": ev.cost_actual_usd,
        "cost_estimate": ev.cost_estimate,
        "window_pct": ev.window_pct,
        "failover": ev.failover,
        "sticky": ev.sticky,
        "pinned": ev.pinned or ev.sticky,
        "ttft_ms": ev.ttft_ms,
        "latency_ms": ev.latency_ms,
    }


class Consumer:
    def __init__(
        self, redis: aioredis.Redis, sessions: async_sessionmaker[AsyncSession], name: str | None = None
    ) -> None:
        self.r = redis
        self.sessions = sessions
        self.name = name or socket.gethostname()
        self._gap = self.r.register_script(GAP_LUA)

    async def setup(self) -> None:
        try:
            await self.r.xgroup_create(REQUEST_STREAM, CONSUMER_GROUP, id="0", mkstream=True)
        except ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise

    async def check_dropped(self) -> int:
        gap = int(await self._gap(keys=[REQUEST_STREAM, DROPPED_KEY], args=[CONSUMER_GROUP]))
        if gap:
            total = int(await self.r.get(DROPPED_KEY) or 0)
            log.error("request stream overflow: %d events dropped (total %d)", gap, total)
            async with self.sessions() as s:
                stmt = insert(OperatorAlert).values(incident=INCIDENT, detail={"dropped": gap, "total": total})
                await s.execute(
                    stmt.on_conflict_do_nothing(
                        index_elements=["incident"], index_where=OperatorAlert.resolved_at.is_(None)
                    )
                )
                await s.commit()
        return gap

    async def _read(self, last_id: str, block_ms: int | None = None) -> list[Entry]:
        got: Any = await self.r.xreadgroup(
            CONSUMER_GROUP, self.name, {REQUEST_STREAM: last_id}, count=BATCH, block=block_ms
        )
        flat: list[Any] = [(i, f) for _, entries in got or [] for i, f in entries]
        gone = [i for i, f in flat if not f]  # pending ids trimmed meanwhile
        if gone:
            await self.r.xack(REQUEST_STREAM, CONSUMER_GROUP, *gone)
        return [(i, f) for i, f in flat if f]

    async def _claim(self) -> list[Entry]:
        got: Any = await self.r.xautoclaim(
            REQUEST_STREAM, CONSUMER_GROUP, self.name, min_idle_time=CLAIM_IDLE_MS, start_id="0", count=BATCH
        )
        stale = list(got[2]) if len(got) > 2 else []  # claimed ids already trimmed: nothing to store
        if stale:
            await self.r.xack(REQUEST_STREAM, CONSUMER_GROUP, *stale)
        return [(i, f) for i, f in got[1] if f]

    async def _store(self, entries: list[Entry]) -> None:
        rows: dict[str, dict[str, Any]] = {}
        used: dict[str, datetime] = {}
        for _, fields in entries:
            try:
                ev = RequestEvent.from_fields(fields)
                row = to_row(ev)
            except (ValueError, TypeError, KeyError) as e:
                log.warning("request event skipped: %s", e)
                continue
            rows[row["request_id"]] = row
            if ev.key_hash:
                used[ev.key_hash] = max(row["ts"], used.get(ev.key_hash, row["ts"]))
        if rows:
            async with self.sessions() as s:
                stmt = insert(RequestEventRow).values(list(rows.values()))
                await s.execute(stmt.on_conflict_do_nothing(index_elements=["request_id"]))
                for key, at in sorted(used.items()):  # sorted: two replicas lock the rows in the same order
                    stale = or_(ApiKey.last_used_at.is_(None), ApiKey.last_used_at <= at - USED_EVERY)
                    await s.execute(
                        update(ApiKey)
                        .where(ApiKey.token_hash == key, stale)
                        .values(last_used_at=at)
                        .execution_options(synchronize_session=False)
                    )
                await s.commit()
        await self.r.xack(REQUEST_STREAM, CONSUMER_GROUP, *[i for i, _ in entries])

    async def step(self, block_ms: int | None = BLOCK_MS) -> int:
        """Store one batch: own pending first, then stale entries of other replicas, then new ones."""
        entries = await self._read("0") or await self._claim()
        if not entries:
            await self.check_dropped()
            entries = await self._read(">", block_ms)
        if entries:
            await self._store(entries)
        return len(entries)

    async def run_forever(self) -> None:
        while True:
            try:
                await self.setup()
                while True:
                    await self.step()
            except asyncio.CancelledError:
                raise
            except (RedisError, SQLAlchemyError, OSError):
                log.warning("request consumer: retrying", exc_info=True)
            except Exception:
                log.exception("request consumer failed; retrying")
            await asyncio.sleep(RETRY_S)
