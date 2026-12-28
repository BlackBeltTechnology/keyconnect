"""Operator alerts (web-security "Operator alerts go to a configurable webhook"). WP-websec.

Other WPs open incidents as `operator_alerts` rows (one open row per incident, unique index); this module
adds the evaluated conditions and is the only sender. Every tick, on one replica at a time (redis lock):

- `catalog_stale`: last accepted models.dev download older than 6 h (opened here, resolved when fresh again);
- `refresh_failure_rate`: more than 20% of connected accounts in `refresh_failing`;
- `gate_login_errors`: 10 or more Keycloak `LOGIN_ERROR` for `kc-gate` in a sliding 5 minutes, read each tick from
  the events the realm stores (`kc-sessions`, `view-events`); resolved once the last 5 minutes hold fewer than 10;

then every unsent open or resolved row is posted to `KEYCONNECT_ALERT_WEBHOOK_URL`: one POST plus up to 3
retries with growing gaps; after the 4th failure that state counts as sent (no more attempts). The webhook URL
may embed a token and is never logged.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, CatalogVersion, OperatorAlert
from . import runtime
from .oidc import KeycloakUnavailable
from .second_check import UNREADABLE

log = logging.getLogger("keyconnect.alerts")

CATALOG_MAX_AGE_S = 6 * 3600
REFRESH_RATE_MAX = 0.20
BURST_N, BURST_WINDOW_MS = 10, 5 * 60 * 1000
GATE_CLIENT = "kc-gate"
EVENTS_MAX = 100  # newest events per tick: more than this in one tick is a burst anyway
EVENTS_AGE_MS = 10 * BURST_WINDOW_MS  # older events are not read; below the 12 windows BURST_KEY remembers
BURST_KEY = "kc:api:alerts:gate_login_errors"
LOCK_KEY = "kc:api:alerts:lock"
BACKOFF_S = (1.0, 2.0, 4.0)  # gaps before the 3 retries

TITLES = {
    "catalog_stale": "Model catalog is stale",
    "refresh_failure_rate": "Account refresh failures",
    "gate_login_errors": "Admin host sign-in failures",
    "backup_failure": "Backup failed",
    "reconcile_drift": "Reconcile drift",
}

Post = Callable[[str, dict[str, Any]], Awaitable[int]]
Sleep = Callable[[float], Awaitable[None]]


async def open_incident(s: AsyncSession, incident: str, detail: dict[str, Any]) -> None:
    """Open one alert per incident (no-op while one is open)."""
    stmt = insert(OperatorAlert).values(incident=incident, detail=detail)
    await s.execute(
        stmt.on_conflict_do_nothing(index_elements=["incident"], index_where=OperatorAlert.resolved_at.is_(None))
    )


async def resolve_incident(s: AsyncSession, incident: str) -> None:
    await s.execute(
        update(OperatorAlert)
        .where(OperatorAlert.incident == incident, OperatorAlert.resolved_at.is_(None))
        .values(resolved_at=datetime.now(UTC))
    )


async def _stored_login_errors(rt: runtime.Runtime) -> list[tuple[int, str]]:
    """(time in ms, event id) of the newest failed `kc-gate` sign-ins Keycloak stores."""
    s = rt.settings
    tok = await rt.oidc.client_credentials(s.sessions_client_id, s.require("sessions_client_secret"))
    url = f"{s.keycloak_url.rstrip('/')}/admin/realms/{s.keycloak_realm}/events"
    params = {"type": "LOGIN_ERROR", "client": GATE_CLIENT, "max": str(EVENTS_MAX)}
    try:
        r = await rt.oidc.http.get(url, params=params, headers={"Authorization": f"Bearer {tok['access_token']}"})
    except httpx.HTTPError as e:
        raise KeycloakUnavailable(type(e).__name__) from e
    if r.status_code != 200:  # 403: kc-sessions lacks `view-events` (realm-sync has not run yet)
        raise KeycloakUnavailable(f"events {r.status_code}")
    return [(int(e["time"]), str(e["id"])) for e in r.json()]


async def read_login_errors(now: float) -> None:
    """Count the failed admin-host sign-ins stored since the last tick. Keycloak being down only delays them."""
    try:
        events = await _stored_login_errors(runtime.get())
    except UNREADABLE as e:
        log.warning("admin host sign-in failures not read from Keycloak: %s", e)
        return
    for time_ms, event_id in sorted(events):
        if time_ms > now * 1000 - EVENTS_AGE_MS:
            await login_error(event_id, time_ms)


async def login_error(event_id: str, time_ms: int) -> None:
    """One failed `kc-gate` sign-in, counted once per event id; 10 within any 5 minutes opens the burst alert."""
    rt = runtime.get()
    if not await rt.redis.zadd(BURST_KEY, {event_id: time_ms}, nx=True):
        return
    await rt.redis.zremrangebyscore(BURST_KEY, "-inf", time_ms - 12 * BURST_WINDOW_MS)
    count = await rt.redis.zcount(BURST_KEY, f"({time_ms - BURST_WINDOW_MS}", time_ms)
    if count >= BURST_N:
        async with rt.db() as s, s.begin():
            await open_incident(s, "gate_login_errors", {"client_id": GATE_CLIENT, "count": count, "window_min": 5})


async def evaluate(now: float) -> None:
    """Open or resolve the evaluated incidents at KeyConnect time `now` (epoch seconds)."""
    rt = runtime.get()
    async with rt.db() as s, s.begin():
        q = select(func.max(CatalogVersion.fetched_at)).where(
            CatalogVersion.source == "models.dev", CatalogVersion.accepted.is_(True)
        )
        last = (await s.execute(q)).scalar_one_or_none()
        if last is not None:  # never accepted: WP-gateway's first-run alert covers it
            age = now - last.timestamp()
            if age > CATALOG_MAX_AGE_S:
                await open_incident(s, "catalog_stale", {"last_success": last.isoformat(), "age_min": int(age // 60)})
            else:
                await resolve_incident(s, "catalog_stale")

        rows = await s.execute(
            select(Account.status, func.count()).where(Account.status != "disconnected").group_by(Account.status)
        )
        counts: dict[str, int] = {str(k): int(v) for k, v in rows.all()}
        connected, failing = sum(counts.values()), counts.get("refresh_failing", 0)
        if connected and failing / connected > REFRESH_RATE_MAX:
            pct = round(100 * failing / connected)
            await open_incident(
                s, "refresh_failure_rate", {"rate_pct": pct, "failing": failing, "connected": connected}
            )
        else:
            await resolve_incident(s, "refresh_failure_rate")

        now_ms = int(now * 1000)
        if await rt.redis.zcount(BURST_KEY, f"({now_ms - BURST_WINDOW_MS}", "+inf") < BURST_N:
            await resolve_incident(s, "gate_login_errors")


def message(a: OperatorAlert, resolved: bool) -> dict[str, Any]:
    title = TITLES.get(a.incident.split(":", 1)[0], a.incident)
    if a.incident == "refresh_failure_rate":
        title = f"{title}: {a.detail.get('rate_pct')}% of connected accounts"
    return {
        "incident": a.incident,
        "status": "resolved" if resolved else "open",
        "title": f"Resolved: {title}" if resolved else title,
        "detail": a.detail,
        "opened_at": a.opened_at.isoformat(),
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
    }


async def deliver(url: str, body: dict[str, Any], post: Post, sleep: Sleep) -> bool:
    """One POST plus up to 3 retries with backoff; True when the webhook took it (2xx)."""
    for attempt in range(len(BACKOFF_S) + 1):
        if attempt:
            await sleep(BACKOFF_S[attempt - 1])
        try:
            status = await post(url, body)
            if 200 <= status < 300:
                return True
            log.warning("alert webhook answered %d for %s (attempt %d)", status, body["incident"], attempt + 1)
        except httpx.HTTPError as e:
            log.warning("alert webhook failed for %s (attempt %d): %s", body["incident"], attempt + 1, type(e).__name__)
    log.error("alert %s (%s) not delivered after %d attempts", body["incident"], body["status"], len(BACKOFF_S) + 1)
    return False


async def send_pending(post: Post, sleep: Sleep = asyncio.sleep) -> int:
    """Post every unsent open and resolved alert; returns the number of messages handled."""
    rt = runtime.get()
    url = rt.settings.alert_webhook_url
    if not url:
        return 0
    handled = 0
    async with rt.db() as s:
        q = select(OperatorAlert).where(
            (OperatorAlert.sent_open.is_(False))
            | (OperatorAlert.resolved_at.is_not(None) & OperatorAlert.sent_resolved.is_(False))
        )
        for a in (await s.scalars(q.order_by(OperatorAlert.id))).all():
            if not a.sent_open:
                await deliver(url, message(a, False), post, sleep)
                a.sent_open, handled = True, handled + 1
                await s.commit()
            if a.resolved_at is not None and not a.sent_resolved:
                await deliver(url, message(a, True), post, sleep)
                a.sent_resolved, handled = True, handled + 1
                await s.commit()
    return handled


async def tick(post: Post, sleep: Sleep = asyncio.sleep) -> None:
    """One evaluation and send round, on one replica at a time."""
    rt = runtime.get()
    token = uuid.uuid4().hex
    if not await rt.redis.set(LOCK_KEY, token, nx=True, ex=120):
        return
    try:
        now = await rt.now()
        await read_login_errors(now)
        await evaluate(now)
        await send_pending(post, sleep)
    finally:
        if await rt.redis.get(LOCK_KEY) == token:
            await rt.redis.delete(LOCK_KEY)


# ---------------------------------------------------------------------------------------------- service

_state: dict[str, Any] = {"task": None, "http": None}


def _poster(http: httpx.AsyncClient) -> Post:
    async def post(url: str, body: dict[str, Any]) -> int:
        return (await http.post(url, json=body)).status_code

    return post


async def _loop() -> None:
    http = _state["http"]
    while True:
        try:
            await tick(_poster(http))
        except Exception:
            log.exception("operator alert tick failed")
        await asyncio.sleep(runtime.get().settings.alert_interval_s)


async def start() -> None:
    _state["http"] = httpx.AsyncClient(timeout=10.0, follow_redirects=False)
    _state["task"] = asyncio.create_task(_loop())


async def stop() -> None:
    task = _state["task"]
    if task is not None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    if _state["http"] is not None:
        await _state["http"].aclose()
    _state["task"] = _state["http"] = None
