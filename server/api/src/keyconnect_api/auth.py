"""Who is calling: one FastAPI dependency per route class (web-security), frozen signatures (wave 0).

Identity comes from the validated session, bearer token or API key; group and admin role ALWAYS from
the synced membership store (identity), never from token claims or request input. Handlers depend on
these and nothing else (API keys: `keyauth.api_key_principal`, WP-gateway). Tests of other WPs use
`app.dependency_overrides[web_principal] = lambda: Principal(...)`.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, Request
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Device
from .errors import Code, KeyConnectError, group_required, unauthenticated, unavailable
from .security import appversion, ratelimit, runtime, sessions
from .security.oidc import KeycloakUnavailable, TokenInvalid

log = logging.getLogger(__name__)

GroupState = Literal["one", "none", "many"]

REREAD_S = 30.0
REREAD_QUEUE = 50  # re-reads waiting at once (per process)
REREAD_WAIT_S = 2.0  # a request waits at most this long for the re-read (it queues behind a full sync's lock)
_reread: dict[str, float] = {}  # user id -> monotonic time of the last group re-read (per process)
_rereading: set[asyncio.Task[object]] = set()  # running re-reads (strong refs until they finish)


def _due(user_id: str) -> bool:
    """At most one Keycloak re-read per user without exactly one group every REREAD_S seconds."""
    now = time.monotonic()
    if now - _reread.get(user_id, -REREAD_S) < REREAD_S:
        return False
    if len(_reread) > 10_000:  # drop expired stamps first: a clear lets every user re-read at once
        for uid in [u for u, t in _reread.items() if now - t >= REREAD_S]:
            del _reread[uid]
        if len(_reread) > 10_000:  # 10k users without a group inside 30 s: bound memory over Keycloak load
            _reread.clear()
    _reread[user_id] = now
    return True


async def _reread_group(user_id: str) -> None:
    """Re-read one user from Keycloak, waiting at most REREAD_WAIT_S; the read itself runs on in the background
    (it holds the sync lock and a session, so it is never cancelled half way). Any failure keeps the store."""
    from .identity import service as identity_service

    if len(_rereading) >= REREAD_QUEUE:  # behind a long sync: no herd on the lock; the next sync brings the group
        return
    try:
        task = asyncio.ensure_future(identity_service.get().user(user_id))
    except Exception as e:  # no identity service in this process: the store stays authoritative
        log.warning("group re-read not started: %s", e)
        return
    _rereading.add(task)
    task.add_done_callback(_reread_done)
    try:
        await asyncio.wait_for(asyncio.shield(task), REREAD_WAIT_S)
    except TimeoutError:
        log.info("group re-read of %s still queued after %.0f s; answering from the store", user_id, REREAD_WAIT_S)
    except Exception:  # logged by _reread_done
        pass


def _reread_done(task: asyncio.Task[object]) -> None:
    _rereading.discard(task)
    if not task.cancelled() and task.exception() is not None:
        log.warning("group re-read failed (stored state kept): %s", task.exception())


PrincipalKind = Literal["web", "app", "gate", "api_key"]


@dataclass(frozen=True)
class Principal:
    user_id: str
    group_id: str | None  # set only when group_state == "one"
    group_state: GroupState
    is_admin: bool
    kind: PrincipalKind
    session_id: str | None = None  # web/gate session id hash, desktop Keycloak session id
    key_hash: str | None = None  # api_key only: LiteLLM hashed token

    def require_group(self) -> str:
        """Group-scoped routes: 403 "Your account needs exactly one group" unless exactly one group."""
        if self.group_state != "one" or not self.group_id:
            raise group_required()
        return self.group_id


async def resolve(
    user_id: str, kind: PrincipalKind, session_id: str | None, db: AsyncSession | None = None
) -> Principal:
    """Group and role from the membership store; a user not synced yet is read from Keycloak once."""
    from .identity import keycloak, store
    from .identity import service as identity_service

    r = await store.resolve(user_id, db)
    if r is None:
        try:
            await identity_service.get().user(user_id)
        except keycloak.KeycloakUnavailable:
            raise unavailable() from None
        r = await store.resolve(user_id)
    elif r.group_state != "one" and _due(user_id):
        # stored before the admin gave the group (a sync between "created" and "added to a group"): re-read from
        # Keycloak now instead of refusing until the next sync; any failure keeps the stored state
        await _reread_group(user_id)
        r = await store.resolve(user_id) or r
    if r is None or not r.enabled:
        raise unauthenticated()
    return Principal(r.user_id, r.group_id, r.group_state, r.is_admin, kind, session_id)


async def web_principal(request: Request) -> Principal:
    """`/api/web/*`: `__Host-` session cookie (idle 8 h, absolute 30 d), single-flight refresh."""
    sid = request.cookies.get(sessions.SESSION_COOKIE)
    if not sid:
        raise unauthenticated()
    rt = runtime.get()
    try:
        async with rt.db() as db:
            row = await sessions.load(rt, db, sid, "web")
            if row is None:
                raise unauthenticated()
            await db.commit()  # frees the connection: a refresh may wait on the lock holder, who needs one
            try:
                await sessions.fresh_tokens(
                    rt, row, rt.settings.web_client_id, rt.settings.require("web_client_secret")
                )
            except sessions.SessionEnded:
                raise unauthenticated() from None
            except sessions.RefreshBusy:
                raise unavailable() from None
            await sessions.touch(rt, row)
            who = await resolve(row.user_id, "web", row.id_hash, db)
            await db.commit()
        await ratelimit.hit(rt, "api", who.user_id)
        if request.method == "POST" and request.url.path == "/api/web/keys":  # key creation, before the handler
            await ratelimit.hit(rt, "keys", who.user_id)
    except (SQLAlchemyError, RedisError, OSError):
        raise unavailable() from None
    return who


async def web_csrf(request: Request) -> None:
    """State-changing `/api/web/*` calls: `X-CSRF-Token` must match the session (derived from its id)."""
    sid = request.cookies.get(sessions.SESSION_COOKIE)
    if not sid:
        raise unauthenticated()
    if not sessions.csrf_ok(runtime.get(), sid, request.headers.get("X-CSRF-Token")):
        raise KeyConnectError(403, Code.CSRF, "This page is out of date, please reload it")


async def app_principal(request: Request) -> Principal:
    """`/api/app/*`: Keycloak bearer access token with `azp` = desktop client; then `X-KeyConnect-App`
    below `minAppVersion`, missing or malformed -> 426 `keyconnect_app_update_required` with update info."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise unauthenticated()
    rt = runtime.get()
    try:
        claims = await rt.oidc.verify(token.strip(), azp=rt.settings.desktop_client_id)
    except TokenInvalid:
        raise unauthenticated() from None
    except KeycloakUnavailable:
        raise unavailable() from None
    if claims.get("typ", "Bearer") != "Bearer":
        raise unauthenticated()
    if appversion.below(request.headers.get(appversion.HEADER), rt.settings.min_app_version):
        raise app_update_required(rt.settings.min_app_version, rt.settings.origin)
    try:
        async with rt.db() as db:
            if claims.get("sid") and await db.scalar(
                select(Device.id).where(Device.keycloak_session_id == claims["sid"], Device.revoked_at.is_not(None))
            ):
                raise unauthenticated()  # revoked device: refused now, not at token expiry
            who = await resolve(str(claims["sub"]), "app", claims.get("sid"), db)
        await ratelimit.hit(rt, "api", who.user_id)
        return who
    except (SQLAlchemyError, RedisError, OSError):
        raise unavailable() from None


def app_update_required(min_app_version: str, origin: str) -> KeyConnectError:
    return KeyConnectError(
        426,
        Code.APP_UPDATE_REQUIRED,
        "KeyConnect must be updated",
        extra={
            "min_app_version": min_app_version,
            "update_manifest_url": f"{origin}/updates/latest.json",
            "download_url": f"{origin}/download",
        },
    )


WebUser = Annotated[Principal, Depends(web_principal)]
AppUser = Annotated[Principal, Depends(app_principal)]
