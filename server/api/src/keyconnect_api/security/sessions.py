"""Server-held browser sessions (BFF) and admin-gate sessions (`web_sessions`).

The cookie holds an opaque random id; Postgres holds only its HMAC (`id_hash`) and the AES-GCM sealed OIDC
tokens. The CSRF token is derived from the id (HMAC), so a token of another session never matches. Web
sessions: idle 8 h, absolute 30 days. Gate sessions: 8 h, host-scoped. An expired access token is refreshed
single-flight per session through the redis-kc lock `kc:api:sesslock:{id_hash}` (10 s TTL, shared by every
replica); a waiter re-reads once after the lock frees or expires and otherwise answers a retryable 503.
"""

import asyncio
import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import asdict
from datetime import UTC, datetime

from keyconnect_plugin.ledger import keys
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..accounts.crypto import KeyRing
from ..db.models import WebSession
from .oidc import GrantRejected, KeycloakUnavailable, Tokens
from .runtime import Runtime

SESSION_COOKIE = "__Host-kc-session"
GATE_COOKIE = "__Host-kc-gate"
LOGIN_COOKIE = "__Host-kc-login"
IDLE_S = 8 * 3600
ABSOLUTE_S = 30 * 86400
GATE_S = 8 * 3600
LOCK_TTL_MS = 10_000
REFRESH_SKEW_S = 10
_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"


class SessionEnded(Exception):
    """Keycloak refused the refresh (reuse, logout, revoked): the session is revoked."""


class RefreshBusy(Exception):
    """Another request holds the refresh lock and no fresh token appeared: retryable 503."""


def _mac(secret: str, purpose: str, sid: str) -> bytes:
    return hmac.new(secret.encode(), f"{purpose}:{sid}".encode(), hashlib.sha256).digest()


def id_hash(rt: Runtime, sid: str) -> str:
    return _mac(rt.settings.require("session_secret"), "sid", sid).hex()


def csrf_token(rt: Runtime, sid: str) -> str:
    return base64.urlsafe_b64encode(_mac(rt.settings.require("session_secret"), "csrf", sid)).rstrip(b"=").decode()


def csrf_ok(rt: Runtime, sid: str, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(csrf_token(rt, sid), token or "")


GATE_HINT_S = 180 * 86400


def gate_hint(rt: Runtime, user_id: str) -> str:
    """Value of the gate's hint cookie: which admin last signed in to the gate in this browser, signed, so the next
    gate sign-in can ask Keycloak for the level that admin's record needs. Names no secret; a forged one is ignored."""
    mac = base64.urlsafe_b64encode(_mac(rt.settings.require("session_secret"), "gatehint", user_id)).rstrip(b"=")
    return f"{user_id}.{mac.decode()}"


def gate_hint_user(rt: Runtime, value: str | None) -> str | None:
    user_id, _, _ = (value or "").rpartition(".")
    return user_id if user_id and hmac.compare_digest(gate_hint(rt, user_id), value or "") else None


def dt(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, UTC)


def seal_tokens(rt: Runtime, t: Tokens) -> tuple[bytes, str]:
    return KeyRing.from_settings(rt.settings).seal_json(asdict(t))


def tokens_of(rt: Runtime, row: WebSession) -> Tokens:
    return Tokens(**KeyRing.from_settings(rt.settings).open_json(row.token_blob, row.key_id))


async def create(
    rt: Runtime,
    db: AsyncSession,
    *,
    kind: str,
    host: str,
    user_id: str,
    tokens: Tokens,
    keycloak_sid: str | None,
    auth_time: float | None = None,
    acr: str | None = None,
) -> str:
    """Insert a session; returns the cookie value (the only place the raw id exists)."""
    now = await rt.now()
    sid = secrets.token_urlsafe(32)
    blob, key_id = seal_tokens(rt, tokens)
    absolute = now + (GATE_S if kind == "gate" else ABSOLUTE_S)
    db.add(
        WebSession(
            id_hash=id_hash(rt, sid),
            kind=kind,
            host=host,
            user_id=user_id,
            keycloak_sid=keycloak_sid,
            token_blob=blob,
            key_id=key_id,
            csrf_hash=hashlib.sha256(csrf_token(rt, sid).encode()).hexdigest(),
            auth_time=dt(auth_time) if auth_time else None,
            acr=acr,
            created_at=dt(now),
            last_seen_at=dt(now),
            idle_expires_at=dt(min(now + (GATE_S if kind == "gate" else IDLE_S), absolute)),
            absolute_expires_at=dt(absolute),
        )
    )
    return sid


def live(row: WebSession | None, now: float) -> bool:
    return (
        row is not None
        and row.revoked_at is None
        and row.idle_expires_at.timestamp() > now
        and row.absolute_expires_at.timestamp() > now
    )


async def load(rt: Runtime, db: AsyncSession, sid: str, kind: str, host: str | None = None) -> WebSession | None:
    """The live session for this cookie value, else None (unknown, revoked, idle or absolute timeout)."""
    row = await db.get(WebSession, id_hash(rt, sid), populate_existing=True)
    if row is None or row.kind != kind or (host is not None and row.host != host):
        return None
    return row if live(row, await rt.now()) else None


async def touch(rt: Runtime, row: WebSession) -> None:
    """A request on the session: push the idle deadline (never past the absolute one)."""
    now = await rt.now()
    row.last_seen_at = dt(now)
    if row.kind == "web":
        row.idle_expires_at = dt(min(now + IDLE_S, row.absolute_expires_at.timestamp()))


async def revoke(rt: Runtime, db: AsyncSession, row: WebSession) -> None:
    row.revoked_at = dt(await rt.now())


async def revoke_keycloak(rt: Runtime, db: AsyncSession, *, keycloak_sid: str | None, user_id: str | None) -> int:
    """Back-channel logout: end the sessions of one Keycloak session (or every session of the user)."""
    q = update(WebSession).where(WebSession.revoked_at.is_(None)).values(revoked_at=dt(await rt.now()))
    q = q.where(WebSession.keycloak_sid == keycloak_sid) if keycloak_sid else q.where(WebSession.user_id == user_id)
    result = await db.execute(q)
    return int(getattr(result, "rowcount", 0) or 0)


async def _read(rt: Runtime, key: str) -> WebSession | None:
    async with rt.db() as db:
        return (await db.execute(select(WebSession).where(WebSession.id_hash == key))).scalar_one_or_none()


async def fresh_tokens(rt: Runtime, row: WebSession, client_id: str, secret: str) -> Tokens:
    """The session's tokens with a usable access token, refreshing single-flight across replicas."""
    toks = tokens_of(rt, row)
    if toks.expires_at - REFRESH_SKEW_S > await rt.now():
        return toks
    lock = keys.api_session_lock(session_id=row.id_hash)
    me = secrets.token_hex(8)
    if await rt.redis.set(lock, me, nx=True, px=LOCK_TTL_MS):
        try:
            return await _refresh(rt, row.id_hash, client_id, secret)
        finally:
            await rt.redis.eval(_RELEASE, 1, lock, me)  # type: ignore[misc]
    deadline = time.monotonic() + LOCK_TTL_MS / 1000 + 0.5
    while time.monotonic() < deadline and await rt.redis.exists(lock):
        await asyncio.sleep(0.05)
    again = await _read(rt, row.id_hash)  # one re-read after the lock freed or expired
    now = await rt.now()
    if again is None or not live(again, now):
        raise SessionEnded()
    toks = tokens_of(rt, again)
    if toks.expires_at - REFRESH_SKEW_S > now:
        return toks
    raise RefreshBusy()


async def _refresh(rt: Runtime, key: str, client_id: str, secret: str) -> Tokens:
    async with rt.db() as db:
        row = (await db.execute(select(WebSession).where(WebSession.id_hash == key))).scalar_one_or_none()
        now = await rt.now()
        if row is None or not live(row, now):
            raise SessionEnded()
        toks = tokens_of(rt, row)
        if toks.expires_at - REFRESH_SKEW_S > now:  # another replica refreshed just before we took the lock
            return toks
        if not toks.refresh_token:
            raise SessionEnded()
        try:
            body = await rt.oidc.refresh(client_id, secret, toks.refresh_token)
        except GrantRejected:
            row.revoked_at = dt(now)
            await db.commit()
            raise SessionEnded() from None
        except KeycloakUnavailable:
            raise RefreshBusy() from None
        new = Tokens.from_response(body, await rt.now(), toks)
        row.token_blob, row.key_id = seal_tokens(rt, new)
        await db.commit()
        return new
