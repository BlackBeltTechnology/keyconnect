"""Window snapshots on the keyconnect-api side (quota "Window snapshots from headers and usage endpoints",
"Usage endpoints polled every 15 minutes"; tasks 7.1, 7.101).

- `parse_usage`: usage-endpoint bodies -> `WindowReading`s (header parsing lives in the plugin's
  `keyconnect_plugin.quota_headers`, called by the success hook).
- `record`: one reading set -> `quota_snapshots` (latest per account and window) and redis-kc `kc:win:*`
  through `Ledger.observe_window`. Used by `poll` and by whoever persists header snapshots from the stream.
- `poll`: read one account's usage endpoint (an expired token is refreshed first); any failure (timeout, 5xx, bad
  body) leaves snapshots as they were.
- `_record_reading`: a reading of a plan without quota headers (Z.ai, Kimi, Gemini). The ledger divides its increase
  among the lanes and may keep the stored reset time (`kc_observe_window`); a window a fully readable answer no longer
  lists is removed (change shared-plans-and-litellm-1-116, D1a to D1c).
- `first_reading`: right after a connect, at most 10 s, never fails the connect (D2).
- `poll_due`: every active account whose provider has a usage endpoint, at most once per 15 min each. Idle ones
  every 15 min plus a per-account jitter (0-5 min; the first poll comes that jitter after the first look), so polls
  spread out. Waited-for ones (shared with the group or all groups, percent plan, usage unknown: no snapshot, or one
  older than min(2 window lengths, 2 h)) as soon as the 15 min allow, without jitter. Nobody records who waits, so a
  shared account with unknown usage counts as waited for (build log decision). Accounts needing login (any status but
  active) and accounts without a usage endpoint are never polled. A poll is not use: it touches neither `kc:active`
  (refresh timing) nor `request_events` (KPIs).
- `usage_flips`: each runner tick, one `account.changed` (owner + group) when a shared account's usage turns
  unknown (a snapshot crossed its freshness bound) or known again (fresh snapshot), so open views converge (F208).
"""

import asyncio
import hashlib
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from keyconnect_plugin import quota as gate
from keyconnect_plugin.ledger import keys
from keyconnect_plugin.ledger.ops import Ledger
from keyconnect_plugin.quota_headers import WindowReading
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from ..db.models import Account, AccountCredential, QuotaSnapshot
from . import definitions, oauth, refresh
from .service import Deps

log = logging.getLogger("keyconnect.accounts.quota")
POLL_EVERY_S = 15 * 60
POLL_JITTER_S = 5 * 60
FIRST_READING_S = 10
MAX_RETRY_AFTER_S = 6 * 3600  # a larger Retry-After is capped: usage would stay unknown too long
MONTH_S = 30 * 86400
MAX_WINDOW_S = 366 * 86400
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


def _window_name(secs: int) -> str | None:
    return next((f"{secs // u}{k}" for k, u in (("d", 86400), ("h", 3600), ("m", 60)) if secs % u == 0), None)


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
        name = _window_name(secs)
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


# ---------------------------------------------------------------- Z.ai, Kimi, Gemini (D1): no quota headers
class _Rows:
    """Windows of one answer: a window told twice counts with the higher use. `unreadable`: a row could not be read."""

    def __init__(self, now_ms: int):
        self.now_ms, self.unreadable = now_ms, False
        self.windows: dict[str, WindowReading] = {}

    def add(self, name: str | None, used: float | None, reset_ms: int | None) -> None:
        length = length_s(name or "")
        if not name or used is None or not 0 < length <= MAX_WINDOW_S:
            self.unreadable = True
            return
        if reset_ms is None or not self.now_ms < reset_ms <= self.now_ms + 2 * length * 1000:
            # not sent (or no time this window can end at): a full window from now
            reset_ms = self.now_ms + length * 1000
        old = self.windows.get(name)
        if old is None or used > old.used_pct:
            self.windows[name] = WindowReading(name, _pct(used), reset_ms, length)


def _list(rows: _Rows, v: Any) -> list[dict[str, Any]]:
    """The objects of a list; anything else is unreadable (missing is not)."""
    items = v if isinstance(v, list) else []
    good = [i for i in items if isinstance(i, dict)]
    rows.unreadable |= len(good) != len(items) or not isinstance(v, list | None)
    return good


def _zai(b: dict[str, Any], rows: _Rows) -> None:
    data = b.get("data")
    if b.get("success") is not True or not isinstance(data, dict):
        return
    for limit in _list(rows, data.get("limits")):
        if limit.get("type") == "TIME_LIMIT":  # tool calls: they don't limit chat
            continue
        n = _num(limit.get("number"))
        unit = _num(limit.get("unit")) if limit.get("type") == "TOKENS_LIMIT" and n else None
        name = f"{int(n or 0)}h" if unit == 3 else f"{int(n or 0) * 7}d" if unit == 6 else None
        reset = _num(limit.get("nextResetTime"))
        rows.add(name, _num(limit.get("percentage")), int(reset) if reset else None)


_KIMI_UNIT_S = {"SECOND": 1, "MINUTE": 60, "HOUR": 3600, "DAY": 86400, "WEEK": 7 * 86400, "MONTH": MONTH_S}
_KIMI_RATIOS = {"limit_5h": "5h", "limit_week": "7d", "limit_month_total": "1mo"}


def _kimi_used(detail: dict[str, Any]) -> float | None:
    """Percent used of a counter; a bare limit means nothing used."""
    limit = _num(detail.get("limit"))
    if not limit:
        return None
    if detail.get("used") is not None:
        used = _num(detail["used"])
    elif detail.get("remaining") is not None:
        left = _num(detail["remaining"])
        used = None if left is None else max(0.0, limit - left)
    else:
        used = 0.0
    return None if used is None else used / limit * 100


def _kimi(b: dict[str, Any], rows: _Rows) -> None:
    for item in _list(rows, b.get("limits")):
        w, detail = item.get("window"), item.get("detail")
        if not isinstance(w, dict) or not isinstance(detail, dict):
            rows.unreadable = True
            continue
        unit = str(w.get("timeUnit")).removeprefix("TIME_UNIT_")
        secs = int((_num(w.get("duration")) or 0) * _KIMI_UNIT_S.get(unit, 0))
        name = "1mo" if secs == MONTH_S else _window_name(secs) if secs else None
        rows.add(name, _kimi_used(detail), _iso_ms(detail.get("resetTime")))
    week, ratios = b.get("usage"), b.get("usages")
    if isinstance(week, dict):
        rows.add("7d", _kimi_used(week), _iso_ms(week.get("resetTime")))
    if isinstance(ratios, dict):
        for key, row in ratios.items():
            if not key.startswith("limit_"):
                continue
            r = row if isinstance(row, dict) else {}
            ratio = _num(r.get("used_ratio"))
            rows.add(_KIMI_RATIOS.get(key), None if ratio is None else ratio * 100, _iso_ms(r.get("reset_time")))
    rows.unreadable |= not isinstance(week, dict | None) or not isinstance(ratios, dict | None)


def _gemini(b: dict[str, Any], rows: _Rows) -> None:
    for bucket in _list(rows, b.get("buckets")):  # one per model: the fullest counts
        left = _num(bucket.get("remainingFraction"))
        rows.add("1d", None if left is None else max(0.0, 1 - left) * 100, _iso_ms(bucket.get("resetTime")))


_BY_READING = {"zai": _zai, "kimi": _kimi, "gemini": _gemini}


def read_all(fmt: str, body: Any, now_ms: int) -> tuple[list[WindowReading], bool]:
    """(the windows read, True when the answer has no row it can't read: a window it doesn't list is gone, D1c)."""
    rows = _Rows(now_ms)
    if isinstance(body, dict):
        _BY_READING[fmt](body, rows)
    return list(rows.windows.values()), bool(rows.windows) and not rows.unreadable


def parse_usage(fmt: str | None, body: Any, now_ms: int) -> list[WindowReading]:
    if not isinstance(body, dict):
        return []
    if fmt == "anthropic":
        return _anthropic(body)
    if fmt == "wham":
        return _wham(body, now_ms)
    if fmt == "copilot":
        return _copilot(body)
    return read_all(fmt, body, now_ms)[0] if fmt in _BY_READING else []


async def read_usage(deps: Deps, d: definitions.Definition, credential: str) -> dict[str, Any] | None:
    """The raw answer of the definition's usage endpoint, an error answer too (`no_plan` reads it); None when there is
    no endpoint or no answer. Never logs the answer."""
    if not d.quota.usage_url:
        return None
    try:
        return (await deps.provider.usage_answer(d, credential))[1]
    except oauth.ProviderError as e:
        log.warning("usage read of %s failed: %s", d.id, e)
        return None


def no_plan(d: definitions.Definition, body: dict[str, Any] | None) -> bool:
    """The usage answer says this key has no coding plan (Z.ai: code 500 in the body, naming it)."""
    return (
        d.quota.usage_format == "zai"
        and body is not None
        and str(body.get("code")) == "500"
        and "coding plan" in str(body.get("msg") or "").lower()
    )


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


async def _record_reading(
    deps: Deps, account_id: uuid.UUID, readings: Sequence[WindowReading], complete: bool, asked_ms: int
) -> None:
    """`asked_ms`: when the provider was asked; requests settled since are not in the reading. `complete`: every row was
    read, so a stored window the answer doesn't list is gone."""
    aid, now_ms = str(account_id), int(deps.now() * 1000)
    ledger = Ledger(deps.redis)
    kept = []
    for r in readings:
        await ledger.observe_window(
            aid, r.window, r.used_pct, r.reset_ms, "endpoint", now_ms, r.length_s, asked_ms=asked_ms
        )
        reset = await deps.redis.hget(keys.window(account_id=aid, window=r.window), "reset_ms")
        kept.append(replace(r, reset_ms=int(reset or r.reset_ms)))
    await persist(deps, account_id, kept, "endpoint", now_ms)
    if not complete:
        return
    names = [r.window for r in readings]
    for w in set(await deps.redis.smembers(keys.account_windows(account_id=aid))) - set(names):
        await ledger.forget_window(aid, str(w), now_ms)
    async with deps.sessions() as s, s.begin():
        await s.execute(
            delete(QuotaSnapshot).where(
                QuotaSnapshot.account_id == account_id,
                QuotaSnapshot.window.not_in(names),
                QuotaSnapshot.observed_at <= datetime.fromtimestamp(now_ms / 1000, UTC),
            )
        )


async def _fresh_token(deps: Deps, d: definitions.Definition, cred: AccountCredential) -> AccountCredential | None:
    """The credential with a token that still works: an expired one is refreshed first, at the refresh's own pace after
    a failure. Copilot's usage takes the GitHub token, which doesn't expire."""
    now = deps.now()
    if d.exchange is not None or cred.access_expires_at is None or cred.access_expires_at.timestamp() > now:
        return cred
    if cred.refresh_failures and cred.next_refresh_at and cred.next_refresh_at.timestamp() > now:
        return None
    outcome = await refresh.refresh_account(deps, cred.account_id, now)
    if outcome not in ("refreshed", "fresh", "recovered"):
        log.warning("usage of %s not read: its token could not be refreshed (%s)", cred.account_id, outcome)
        return None
    async with deps.sessions() as s:
        return await s.get(AccountCredential, cred.account_id)


async def poll(deps: Deps, account_id: uuid.UUID, body: dict[str, Any] | None = None) -> bool:
    """One usage-endpoint read; True when it gave at least one snapshot. `body`: an answer the connect already has."""
    async with deps.sessions() as s:
        a = await s.get(Account, account_id)
        cred = await s.get(AccountCredential, account_id)
        d = await definitions.active(s, a.provider_id) if a else None
    if a is None or cred is None or d is None or not d.quota.usage_url:
        return False
    if body is None:
        cred = await _fresh_token(deps, d, cred)
        if cred is None:
            return False
        secret = deps.ring.open_json(cred.ciphertext, cred.key_id)
        token = secret.get("access") or secret.get("refresh") or secret.get("api_key")
    asked_ms = int(deps.now() * 1000)
    try:
        if body is None:
            body = await deps.provider.usage(d, str(token))
    except oauth.ProviderError as e:
        wait = min(e.retry_after_s or 0, MAX_RETRY_AFTER_S)
        if wait > POLL_EVERY_S:  # the provider asks for a longer pause: polling earlier only extends it
            await _defer(deps, account_id, wait)
        log.warning("usage poll of %s failed: %s%s", account_id, e, f" (next poll in {wait} s)" if wait else "")
        return False
    fmt, now_ms = d.quota.usage_format, int(deps.now() * 1000)
    readings, complete = read_all(fmt, body, now_ms) if fmt in _BY_READING else (parse_usage(fmt, body, now_ms), True)
    if not readings:
        log.warning("usage poll of %s (%s) gave no readable window", account_id, d.id)
        return False
    if fmt in _BY_READING:
        await _record_reading(deps, account_id, readings, complete, asked_ms)
    else:
        await record(deps, account_id, readings, "endpoint")
    return True


async def first_reading(deps: Deps, account_id: uuid.UUID, body: dict[str, Any] | None = None) -> None:
    """The first reading right after a connect, outside its transaction, so others are served at once. Claimed like a
    poll (the runner does not repeat it); a failure or a slow answer leaves the usage unknown until the next poll.
    `body`: the answer when the connect asked the usage endpoint already."""
    try:
        if await _claim(deps, account_id, waited=True):
            await asyncio.wait_for(poll(deps, account_id, body), FIRST_READING_S)
    except Exception as e:
        log.warning("first usage reading of %s failed: %s", account_id, type(e).__name__)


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
            shared = a.sharing_enabled or a.shared_all
            out.append((a.id, bool(shared and a.plan in gate.PERCENT_PLANS and unknown)))
    return out


def _usage_key(account_id: uuid.UUID) -> str:
    return f"kc:api:usage_known:{account_id}"


async def usage_flips(deps: Deps) -> list[uuid.UUID]:
    """Shared accounts (with the group or with all groups) whose usage turned known <-> unknown since the last look (as
    the gate sees it: a percent plan without a snapshot, or any snapshot past min(2 window lengths, 2 h)); each gets
    one `account.changed` with `usage_known` to the owner and the people it is shared with (their "Ask <owner>" rows).
    The last state sits in redis-kc and SET ... GET swaps it atomically, so one transition is sent once across
    replicas; the first look at an account sends nothing."""
    now = deps.now()
    async with deps.sessions() as s:
        shared = select(Account).where(Account.sharing_enabled.is_(True) | Account.shared_all.is_(True))
        accounts = list((await s.execute(shared)).scalars())
        ids = [a.id for a in accounts]
        snaps = list((await s.execute(select(QuotaSnapshot).where(QuotaSnapshot.account_id.in_(ids)))).scalars())
        unknown = {q.account_id for q in snaps if stale(q.window, q.observed_at.timestamp(), now)}
        unknown |= {a.id for a in accounts if a.plan in gate.PERCENT_PLANS} - {q.account_id for q in snaps}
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
    # another replica that got here first changed the time: only the one that saw it unchanged polls
    return await deps.redis.set(key, now_ms + POLL_EVERY_S * 1000, px=ttl_ms, get=True) == due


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
