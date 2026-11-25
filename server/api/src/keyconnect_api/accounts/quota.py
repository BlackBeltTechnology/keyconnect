"""Window snapshots on the keyconnect-api side (quota "Window snapshots from headers and usage endpoints",
"Usage endpoints polled every 15 minutes"; tasks 7.1, 7.101).

- `parse_usage`: usage-endpoint bodies -> `WindowReading`s (header parsing lives in the plugin's
  `keyconnect_plugin.quota_headers`, called by the success hook).
- `record`: one reading set -> `quota_snapshots` (latest per account and window) and redis-kc `kc:win:*`
  through `Ledger.observe_window`. Used by `poll` and by whoever persists header snapshots from the stream.
- `poll`: read one account's usage endpoint; any failure (timeout, 5xx, bad body) leaves snapshots as they were.
- `poll_due`: every active account whose provider has a usage endpoint, at most once per 15 min each. Idle ones
  every 15 min plus a per-account jitter (0-5 min; the first poll comes that jitter after the first look), so polls
  spread out. Waited-for ones (shared, percent plan, usage unknown: no snapshot, or one older than min(2 window
  lengths, 2 h)) as soon as the 15 min allow, without jitter. Nobody records who waits, so a shared account with
  unknown usage counts as waited for (build log decision). Accounts needing login (any status but active) and
  accounts without a usage endpoint are never polled. A poll is not use: it touches neither `kc:active` (refresh
  timing) nor `request_events` (KPIs).
- `usage_flips`: each runner tick, one `account.changed` (owner + group) when a shared account's usage turns
  unknown (a snapshot crossed its freshness bound) or known again (fresh snapshot), so open views converge (F208).
"""

import asyncio
import hashlib
import logging
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from keyconnect_plugin import quota as gate
from keyconnect_plugin.ledger import keys
from keyconnect_plugin.ledger.ops import Ledger
from keyconnect_plugin.quota_headers import WindowReading
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..db.models import Account, AccountCredential, QuotaSnapshot
from . import definitions, oauth, refresh
from .service import Deps

log = logging.getLogger("keyconnect.accounts.quota")
POLL_EVERY_S = 15 * 60
POLL_JITTER_S = 5 * 60
MAX_RETRY_AFTER_S = 6 * 3600  # a larger Retry-After is capped: usage would stay unknown too long
MONTH_S = 30 * 86400
_UNIT_S = {"m": 60, "h": 3600, "d": 86400, "mo": MONTH_S}


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, int | float | str):
        return None
    try:
        x = float(v)
    except ValueError:
        return None
    return x if 0 <= x < float("inf") else None


def _iso_ms(v: Any) -> int | None:
    if not isinstance(v, str):
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return int((t if t.tzinfo else t.replace(tzinfo=UTC)).timestamp() * 1000)


def _pct(x: float) -> float:
    return min(round(x, 4), 100.0)


def length_s(window: str) -> int:
    m = re.fullmatch(r"(\d+)(mo|m|h|d)", window)
    return int(m.group(1)) * _UNIT_S[m.group(2)] if m else 0


def _anthropic(b: dict[str, Any]) -> list[WindowReading]:
    out = []
    for field, name in (("five_hour", "5h"), ("seven_day", "7d")):
        w = b.get(field)
        if not isinstance(w, dict):
            continue
        used, reset = _num(w.get("utilization")), _iso_ms(w.get("resets_at"))
        if used is not None and reset is not None:
            out.append(WindowReading(name, _pct(used), reset, length_s(name)))
    return out


def _wham(b: dict[str, Any], now_ms: int) -> list[WindowReading]:
    rl = b.get("rate_limit")
    if not isinstance(rl, dict):
        return []
    out = []
    for field in ("primary_window", "secondary_window"):
        w = rl.get(field)
        if not isinstance(w, dict):
            continue
        used, length = _num(w.get("used_percent")), _num(w.get("limit_window_seconds"))
        after, at = _num(w.get("reset_after_seconds")), _num(w.get("reset_at"))
        reset = now_ms + int(after * 1000) if after is not None else int(at * 1000) if at is not None else None
        if used is None or not length or reset is None:
            continue
        secs = int(length)
        name = next((f"{secs // u}{k}" for k, u in (("d", 86400), ("h", 3600), ("m", 60)) if secs % u == 0), None)
        if name:
            out.append(WindowReading(name, _pct(used), reset, secs))
    return out


def _copilot(b: dict[str, Any]) -> list[WindowReading]:
    snaps, reset = b.get("quota_snapshots"), _iso_ms(b.get("quota_reset_date"))
    p = snaps.get("premium_interactions") if isinstance(snaps, dict) else None
    if not isinstance(p, dict) or p.get("unlimited") or reset is None:
        return []
    left = _num(p.get("percent_remaining"))
    return [] if left is None else [WindowReading("1mo", _pct(max(0.0, 100 - left)), reset, MONTH_S)]


def parse_usage(fmt: str | None, body: Any, now_ms: int) -> list[WindowReading]:
    if not isinstance(body, dict):
        return []
    if fmt == "anthropic":
        return _anthropic(body)
    if fmt == "wham":
        return _wham(body, now_ms)
    if fmt == "copilot":
        return _copilot(body)
    return []


def stale(window: str, observed_s: float, now_s: float) -> bool:
    w = gate.Window(window, 0.0, 0, int(observed_s * 1000), length_s(window))
    return gate.stale(w, int(now_s * 1000))


async def persist(
    deps: Deps, account_id: uuid.UUID, readings: Sequence[WindowReading], source: str, observed_ms: int
) -> None:
    """Readings -> `quota_snapshots` only (header snapshots: the plugin already applied them in redis-kc).
    An older observation never replaces a newer one (stream redelivery)."""
    observed = datetime.fromtimestamp(observed_ms / 1000, UTC)
    async with deps.sessions() as s, s.begin():
        for r in readings:
            row = {
                "account_id": account_id,
                "window": r.window,
                "used_pct": r.used_pct,
                "reset_at": datetime.fromtimestamp(r.reset_ms / 1000, UTC),
                "source": source,
                "observed_at": observed,
            }
            q = insert(QuotaSnapshot).values(**row)
            await s.execute(
                q.on_conflict_do_update(
                    index_elements=["account_id", "window"],
                    set_=row,
                    where=QuotaSnapshot.observed_at <= q.excluded.observed_at,
                )
            )


async def record(deps: Deps, account_id: uuid.UUID, readings: Sequence[WindowReading], source: str) -> None:
    if not readings:
        return
    now_ms = int(deps.now() * 1000)
    await persist(deps, account_id, readings, source, now_ms)
    ledger = Ledger(deps.redis)
    for r in readings:
        await ledger.observe_window(str(account_id), r.window, r.used_pct, r.reset_ms, source, now_ms, r.length_s)


async def poll(deps: Deps, account_id: uuid.UUID) -> bool:
    """One usage-endpoint read; True when it gave at least one snapshot."""
    async with deps.sessions() as s:
        a = await s.get(Account, account_id)
        cred = await s.get(AccountCredential, account_id)
        d = await definitions.active(s, a.provider_id) if a else None
    if a is None or cred is None or d is None or not d.quota.usage_url:
        return False
    secret = deps.ring.open_json(cred.ciphertext, cred.key_id)
    token = secret.get("access") or secret.get("refresh") or secret.get("api_key")
    try:
        body = await deps.provider.usage(d, str(token))
    except oauth.ProviderError as e:
        wait = min(e.retry_after_s or 0, MAX_RETRY_AFTER_S)
        if wait > POLL_EVERY_S:  # the provider asks for a longer pause: polling earlier only extends it
            await _defer(deps, account_id, wait)
        log.warning("usage poll of %s failed: %s%s", account_id, e, f" (next poll in {wait} s)" if wait else "")
        return False
    readings = parse_usage(d.quota.usage_format, body, int(deps.now() * 1000))
    if not readings:
        log.info("usage poll of %s gave no readable window", account_id)
        return False
    await record(deps, account_id, readings, "endpoint")
    return True


async def _pollable(deps: Deps) -> list[tuple[uuid.UUID, bool]]:
    """(account, waited for) for every active account whose provider has a usage endpoint."""
    now = deps.now()
    async with deps.sessions() as s:
        accounts = list((await s.execute(select(Account).where(Account.status == "active"))).scalars())
        snaps = (
            await s.execute(select(QuotaSnapshot).where(QuotaSnapshot.account_id.in_([a.id for a in accounts])))
        ).scalars()
        by_account: dict[uuid.UUID, list[QuotaSnapshot]] = {}
        for snap in snaps:
            by_account.setdefault(snap.account_id, []).append(snap)
        out = []
        for a in accounts:
            d = await definitions.active(s, a.provider_id)
            if d is None or not d.quota.usage_url:
                continue
            ws = by_account.get(a.id, [])
            unknown = not ws or any(stale(w.window, w.observed_at.timestamp(), now) for w in ws)
            out.append((a.id, bool(a.sharing_enabled and a.plan in gate.PERCENT_PLANS and unknown)))
    return out


def _usage_key(account_id: uuid.UUID) -> str:
    return f"kc:api:usage_known:{account_id}"


async def usage_flips(deps: Deps) -> list[uuid.UUID]:
    """Shared accounts whose usage turned known <-> unknown since the last look (as `views` shows it: any snapshot
    past min(2 window lengths, 2 h)); each gets one `account.changed` with `usage_known` to the owner and the group
    (their "Ask <owner>" rows). The last state sits in redis-kc and SET ... GET swaps it atomically, so one
    transition is sent once across replicas; the first look at an account sends nothing."""
    now = deps.now()
    async with deps.sessions() as s:
        accounts = list((await s.execute(select(Account).where(Account.sharing_enabled.is_(True)))).scalars())
        ids = [a.id for a in accounts]
        snaps = (await s.execute(select(QuotaSnapshot).where(QuotaSnapshot.account_id.in_(ids)))).scalars()
        unknown = {q.account_id for q in snaps if stale(q.window, q.observed_at.timestamp(), now)}
    flipped: dict[uuid.UUID, bool] = {}
    for aid in ids:
        known = "0" if aid in unknown else "1"
        old = await deps.redis.set(_usage_key(aid), known, get=True, ex=30 * 86400)
        if old is not None and old != known:
            flipped[aid] = known == "1"
    if flipped:
        async with deps.sessions() as s, s.begin():
            for aid, known_now in flipped.items():
                a = await s.get(Account, aid)
                if a is not None:
                    await refresh.notify_status(s, a, usage_known=known_now)
    return list(flipped)


def poll_jitter_s(account_id: uuid.UUID) -> int:
    """Stable per-account delay (0 .. 5 min) added to an idle account's 15 minutes."""
    return int(hashlib.sha256(account_id.bytes).hexdigest(), 16) % POLL_JITTER_S


def poll_wanted(next_ms: int | None, now_ms: int, waited: bool, jitter_s: int) -> bool:
    """`next_ms`: earliest next poll (last poll + 15 min, or the first look's time; None = never looked at).
    A waited-for account is polled as soon as that allows; any other one `jitter_s` later."""
    if next_ms is None:
        return waited
    return now_ms >= next_ms + (0 if waited else jitter_s * 1000)


async def _claim(deps: Deps, account_id: uuid.UUID, waited: bool) -> bool:
    """At most one poll per account per 15 min (test-clock aware: the key holds the earliest next poll). An idle
    account seen for the first time gets the key set to now, so its first poll comes after its jitter."""
    key = keys.api_job_lock(job=f"quotapoll:{account_id}")
    now_ms = int(deps.now() * 1000)
    ttl_ms = 2 * POLL_EVERY_S * 1000
    due = await deps.redis.get(key)
    if due is None and not waited:
        await deps.redis.set(key, now_ms, px=ttl_ms, nx=True)
        return False
    if not poll_wanted(None if due is None else int(due), now_ms, waited, poll_jitter_s(account_id)):
        return False
    await deps.redis.set(key, now_ms + POLL_EVERY_S * 1000, px=ttl_ms)
    return True


async def _defer(deps: Deps, account_id: uuid.UUID, wait_s: int) -> None:
    """Move the account's earliest next poll to now + wait_s (Retry-After)."""
    key = keys.api_job_lock(job=f"quotapoll:{account_id}")
    now_ms = int(deps.now() * 1000)
    await deps.redis.set(key, now_ms + wait_s * 1000, px=(wait_s + 2 * POLL_EVERY_S) * 1000)


async def poll_due(deps: Deps) -> list[uuid.UUID]:
    """Polls every active account with a usage endpoint that is due (see the module doc)."""
    due = [aid for aid, waited in await _pollable(deps) if await _claim(deps, aid, waited)]
    await asyncio.gather(*(poll(deps, aid) for aid in due))
    return due
