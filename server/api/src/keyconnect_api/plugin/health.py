"""Plugin Health page checks (admin-plugin "Health page", "Health diagnostics are safe to show", "Health checks run in
the background"; design D20).

One replica at a time (redis lock) probes every 30 s with a 5-second timeout per check and stores the results in
redis-kc (`kc:api:plugin:health`); the page only reads them, so reloading it probes nothing and never calls LiteLLM's
model-probing `/health` (only `/health/liveliness` and `/health/readiness`). A result carries only a status code
(`ok`, `unreachable`, `timeout`, `auth_failed`, `degraded`, `drift`), latency, last success / failure and a correlation
id; the raw error goes to the (redacted) server log under that id.
"""

import asyncio
import contextlib
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select, text

from ..db.models import AuditEvent, Group, MembershipEffectPending, User
from ..security import logscrub
from ..security import runtime as runtime_mod
from ..security.runtime import Runtime

log = logging.getLogger("keyconnect.plugin.health")
KEY = "kc:api:plugin:health"
LOCK = "kc:api:plugin:health:lock"
INTERVAL_S = 30
TIMEOUT_S = 5.0
REFUSED_WINDOW = timedelta(hours=24)


@dataclass
class Result:
    id: str
    name: str
    status: str  # healthy | issue
    reason: str
    code: str  # ok | unreachable | timeout | auth_failed | degraded | drift
    latency_ms: int | None = None
    last_success: str | None = None
    last_failure: str | None = None
    correlation_id: str | None = None
    details: list[dict[str, Any]] = field(default_factory=list)


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).isoformat()


class Degraded(Exception):
    """A check that answered but is not right; `code` is its status code, `reason` safe text."""

    def __init__(self, code: str, reason: str, details: list[dict[str, Any]] | None = None):
        super().__init__(reason)
        self.code, self.reason, self.details = code, reason, details or []


# returns a one-line healthy reason, or (reason, details) for checks that show values (router settings)
Probe = Callable[[Runtime], Awaitable[str | tuple[str, list[dict[str, Any]]] | None]]


async def _http(url: str, ok: tuple[int, ...] = (200,)) -> httpx.Response:
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False) as c:
        r = await c.get(url)
    if r.status_code in (401, 403):
        raise Degraded("auth_failed", f"Refused with {r.status_code}")
    if r.status_code not in ok:
        raise Degraded("degraded", f"Answered {r.status_code}")
    return r


async def _litellm(rt: Runtime) -> str | None:
    base = rt.settings.litellm_url.rstrip("/")
    await _http(f"{base}/health/liveliness")
    ready = (await _http(f"{base}/health/readiness")).json()
    version = ready.get("litellm_version") if isinstance(ready, dict) else None
    return f"Ready, version {version}" if version else "Ready"


async def _api(rt: Runtime) -> str | None:
    return f"Running {rt.settings.version}"


async def _keycloak(rt: Runtime) -> str | None:
    s = rt.settings
    await _http(f"{s.keycloak_url.rstrip('/')}/realms/{s.keycloak_realm}/.well-known/openid-configuration")
    return "Sign-in is answering"


async def _postgres(rt: Runtime) -> str | None:
    async with rt.db() as db:
        await db.execute(text("SELECT 1"))
    return "Answering"


async def _redis(rt: Runtime) -> str | None:
    await rt.redis.ping()
    return "Answering"


async def _team_mirror(rt: Runtime) -> str | None:
    async with rt.db() as db:
        missing = await db.scalar(
            select(func.count()).select_from(Group).where(Group.deleted_at.is_(None), Group.litellm_team_id.is_(None))
        )
    if missing:
        raise Degraded("drift", f"{missing} group{'s' if missing != 1 else ''} without a LiteLLM team")
    return "Every group has its LiteLLM team"


async def _reconcile(rt: Runtime) -> str | None:
    async with rt.db() as db:
        pending = await db.scalar(select(func.count()).select_from(MembershipEffectPending))
    if pending:
        raise Degraded("degraded", f"{pending} change{'s' if pending != 1 else ''} waiting for the next reconcile")
    return "Nothing waiting"


async def _versions(rt: Runtime) -> str | None:
    return f"KeyConnect {rt.settings.version}"


async def _router(rt: Runtime) -> tuple[str, list[dict[str, Any]]]:
    """Router settings (read-only, set in git): retries, timeouts, cooldowns as LiteLLM runs them."""
    from ..identity import service as identity_service

    cur = (await identity_service.get().ll.call("GET", "/router/settings")).get("current_values") or {}
    keep = ("num_retries", "timeout", "allowed_fails", "cooldown_time", "routing_strategy", "retry_after")
    return "Set in the server configuration", [{"name": k, "value": cur[k]} for k in keep if k in cur]


PROBES: dict[str, tuple[str, Probe]] = {
    "litellm": ("LiteLLM", _litellm),
    "keyconnect-api": ("keyconnect-api", _api),
    "keycloak": ("Keycloak (sign-in)", _keycloak),
    "postgres": ("Postgres", _postgres),
    "redis": ("Redis", _redis),
    "team-mirror": ("LiteLLM team mirror", _team_mirror),
    "reconcile": ("Last reconcile", _reconcile),
    "versions": ("Running versions", _versions),
    "router": ("Router settings", _router),
}


async def refused_edits(rt: Runtime) -> Result:
    """Edits refused on LiteLLM's own pages (the gate's `gate.refused` audit rows, last 24 h)."""
    now = await rt.now()
    since = datetime.fromtimestamp(now, UTC) - REFUSED_WINDOW
    async with rt.db() as db:
        q = (
            select(AuditEvent, User.display_name)
            .outerjoin(User, User.id == AuditEvent.actor)
            .where(AuditEvent.action == "gate.refused", AuditEvent.at >= since)
            .order_by(AuditEvent.id.desc())
            .limit(20)
        )
        rows = (await db.execute(q)).all()
    details = [
        {
            "when": e.at.isoformat() if e.at else None,
            "who": name or e.actor,
            "method": (e.after or {}).get("method", ""),
            "path": (e.after or {}).get("path", ""),
        }
        for e, name in rows
    ]
    if details:
        n = len(details)
        return Result(
            "refused-edits",
            "Edits refused on LiteLLM's pages",
            "issue",
            f"{n} edit{'s' if n != 1 else ''} refused in the last 24 hours",
            "drift",
            details=details,
        )
    return Result("refused-edits", "Edits refused on LiteLLM's pages", "healthy", "None in the last 24 hours", "ok")


async def _one(rt: Runtime, cid: str, name: str, probe: Probe, prev: dict[str, Any]) -> Result:
    t0 = time.monotonic()
    now = time.time()
    try:
        got = await asyncio.wait_for(probe(rt), TIMEOUT_S)
        reason, details = got if isinstance(got, tuple) else (got, [])
        return Result(
            cid,
            name,
            "healthy",
            reason or "Healthy",
            "ok",
            int((time.monotonic() - t0) * 1000),
            _iso(now),
            prev.get("last_failure"),
            details=details,
        )
    except Degraded as e:
        code, reason, details = e.code, e.reason, e.details
    except (TimeoutError, httpx.TimeoutException):
        code, reason, details = "timeout", f"No answer within {int(TIMEOUT_S)} seconds", []
    except Exception as e:  # raw text only to the server log, under the correlation id
        code, reason, details = "unreachable", "", []
        corr = secrets.token_hex(6)
        log.warning("health check %s failed [%s]: %s", cid, corr, logscrub.scrub(f"{type(e).__name__}: {e}"))
        was = {d.get("name"): d.get("value") for d in prev.get("details") or []}
        down = was.get("down_since")
        since = str(down) if prev.get("code") == "unreachable" and down else _iso(now)
        reason = f"not reachable since {since[11:16]}"
        details = [{"name": "down_since", "value": since}]
        return Result(cid, name, "issue", reason, code, None, prev.get("last_success"), _iso(now), corr, details)
    corr = secrets.token_hex(6)
    log.warning("health check %s: %s [%s]", cid, code, corr)
    return Result(
        cid,
        name,
        "issue",
        reason,
        code,
        int((time.monotonic() - t0) * 1000),
        prev.get("last_success"),
        _iso(now),
        corr,
        details,
    )


async def probe_all(rt: Runtime) -> list[Result]:
    prev = await stored(rt)
    by = {c["id"]: c for c in prev}
    out = list(await asyncio.gather(*(_one(rt, cid, name, p, by.get(cid, {})) for cid, (name, p) in PROBES.items())))
    try:
        out.append(await refused_edits(rt))
    except Exception as e:
        log.warning("health refused-edits read failed: %s", type(e).__name__)
    return out


def ordered(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Issues first (page rule: open and on top), then the fixed check order."""
    order = [*PROBES, "refused-edits"]
    return sorted(rows, key=lambda r: (r["status"] != "issue", order.index(r["id"]) if r["id"] in order else 99))


async def stored(rt: Runtime) -> list[dict[str, Any]]:
    try:
        raw = await rt.redis.get(KEY)
    except Exception:
        return []
    return json.loads(raw) if raw else []


async def tick(rt: Runtime) -> None:
    """One background round (only the replica holding the lock probes)."""
    if not await rt.redis.set(LOCK, "1", nx=True, ex=INTERVAL_S - 1):
        return
    results = [asdict(r) for r in await probe_all(rt)]
    await rt.redis.set(KEY, json.dumps(results), ex=INTERVAL_S * 10)


_task: dict[str, asyncio.Task[None]] = {}


async def _loop() -> None:
    while True:
        with contextlib.suppress(Exception):
            await tick(runtime_mod.get())
        await asyncio.sleep(INTERVAL_S)


async def start() -> None:
    _task["t"] = asyncio.create_task(_loop())


async def stop() -> None:
    t = _task.pop("t", None)
    if t:
        t.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await t
