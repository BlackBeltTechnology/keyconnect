"""Token refresh (subscription-accounts: refresh timing, single flight, rotated tokens survive a crash,
refresh errors, refresh failing, fresh token reaches the gateway, login expiry ladder; D6, G31-G33).

`refresh_account` holds a blocking row lock on the account's credential (`SELECT ... FOR UPDATE`,
10 s lock timeout; a job that times out is dropped). A waiter re-reads: a token refreshed after the job
was requested is used as is. The provider's new pair is committed to `pending_refresh` on its own
connection before use, then the stored pair is replaced; `recover_pending` adopts a leftover pending pair
first. Only `invalid_grant` (and a GitHub 401 on the Copilot exchange) means "needs login".
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from keyconnect_plugin.events import AppEventType
from keyconnect_plugin.ledger import keys
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, AccountCredential, Membership, PendingRefresh, User
from ..identity import tenancy
from ..litellm_admin.client import LiteLLMError
from . import definitions, deployments, oauth, schedule, scope, store
from .definitions import Definition
from .service import Deps

log = logging.getLogger("keyconnect.accounts.refresh")
LOCK_TIMEOUT_S = 10
Outcome = Literal["refreshed", "fresh", "dropped", "skipped", "retry", "needs_login", "recovered"]
NOT_REFRESHED = ("disconnected", "removed", "needs_login")


def _dt(t: float) -> datetime:
    return datetime.fromtimestamp(t, UTC)


@dataclass(frozen=True)
class NewToken:
    payload: dict[str, Any]  # sealed into the credential (Copilot: only the GitHub token)
    deploy_key: str
    expires_at: float
    api_base: str | None
    who: str | None = None  # the email (or login) the refresh answer carries, if any


async def _lock(session: AsyncSession, account_id: uuid.UUID) -> AccountCredential | None:
    await session.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT_S}s'"))
    q = select(AccountCredential).where(AccountCredential.account_id == account_id).with_for_update()
    return (await session.execute(q)).scalar_one_or_none()


async def _wants_notice(session: AsyncSession, user_id: str) -> bool:
    u = await session.get(User, user_id)
    return bool(u is None or (u.notification_prefs or {}).get("login_expiry", True))


async def _notice(session: AsyncSession, a: Account, type_: AppEventType, payload: dict[str, Any], dedupe: str) -> None:
    """The login expiry ladder goes to the owner; a group account's to every admin of its group (D24), each once."""
    if a.owner_id is not None:
        if await _wants_notice(session, a.owner_id):
            await tenancy.notify(session, a.owner_id, type_, {"account_id": str(a.id), **payload}, dedupe)
        return
    for uid in await scope.admins(session, a.group_id):
        if await _wants_notice(session, uid):
            await tenancy.notify(session, uid, type_, {"account_id": str(a.id), **payload}, f"{dedupe}:{uid}")


async def _call_provider(deps: Deps, d: Definition, secret: dict[str, Any]) -> NewToken:
    now = deps.now()
    if d.exchange is not None:
        ex = await deps.provider.exchange(d, secret["refresh"])
        return NewToken({"refresh": secret["refresh"]}, ex.token, ex.expires_at, ex.api_base)
    t = await deps.provider.refresh(d, secret["refresh"])
    life = t.expires_in or d.refresh.default_access_lifetime_s
    return NewToken({"access": t.access, "refresh": t.refresh}, t.access, now + life, None, oauth.who_in(d, t))


async def _backfill_email(deps: Deps, d: Definition, a: Account, secret: dict[str, Any], new: NewToken) -> None:
    """An account connected before emails were stored gets it from the refresh answer, else the profile endpoint
    (Copilot: the GitHub token reads the GitHub profile)."""
    if a.provider_email is not None or d.identity is None:
        return
    token = secret["refresh"] if d.exchange is not None else new.payload["access"]
    a.provider_email = new.who or await deps.provider.profile_email(d, token)


async def _write_pending(deps: Deps, account_id: uuid.UUID, payload: dict[str, Any]) -> None:
    """Committed on its own connection, so it survives a crash before the stored pair is replaced."""
    blob, key_id = deps.ring.seal_json(payload)
    async with deps.sessions() as s, s.begin():
        row = await s.get(PendingRefresh, account_id)
        if row is None:
            s.add(PendingRefresh(account_id=account_id, ciphertext=blob, key_id=key_id))
        else:
            row.ciphertext, row.key_id = blob, key_id


def _store(deps: Deps, d: Definition, cred: AccountCredential, new: NewToken, now: float) -> None:
    if d.exchange is None:  # Copilot: the GitHub token never changes, its ciphertext stays as is
        cred.ciphertext, cred.key_id = deps.ring.seal_json(new.payload)
    cred.issued_at = cred.last_refresh_at = _dt(now)
    cred.access_expires_at = _dt(new.expires_at)
    lifetime = d.refresh.refresh_token_lifetime_s
    if lifetime and d.exchange is None:
        cred.refresh_expires_at = _dt(now + lifetime)
    iv = schedule.keepalive_interval(d.refresh.min_interval_s, lifetime)
    cred.next_refresh_at = _dt(now + schedule.jittered(iv)) if iv else None
    cred.refresh_failures, cred.first_failure_at, cred.last_error = 0, None, None


async def _push(deps: Deps, session: AsyncSession, a: Account, cred: AccountCredential, new: NewToken) -> None:
    """One `/model/update` with only `api_key` and `kc_token_expires` (G33)."""
    assert a.deployment_id
    body = deployments.token_body(a.deployment_id, new.deploy_key, store.ms(cred.access_expires_at))
    if new.api_base:
        body["litellm_params"]["api_base"] = new.api_base
    try:
        await deployments.update(session, deps.litellm, a.deployment_id, body)
        cred.deployment_synced = True
    except (LiteLLMError, OSError) as e:
        log.warning("deployment token write failed for %s: %s", a.id, e)
        cred.deployment_synced = False
        now = deps.now()
        cred.refresh_failures += 1  # counts failed writes while unsynced (backoff); mirrored as 1
        cred.first_failure_at = cred.first_failure_at or _dt(now)
        cred.next_refresh_at = _dt(now + schedule.backoff_s(cred.refresh_failures))
        cred.last_error = "deployment_write"


async def notify_status(session: AsyncSession, a: Account, **extra: Any) -> None:
    """`account.changed` to the owner and every member of the account's group or groups (their "Ask <owner>" rows
    follow it, subscription-accounts "Sign in again only on a revoked grant"); `extra` joins the payload."""
    payload = {"account_id": str(a.id), "status": a.status, **extra}
    members = [a.owner_id] if a.owner_id else []  # a group account has no owner (D24)
    if a.group_id:
        q = select(Membership.user_id).where(Membership.group_id == a.group_id, Membership.kind == "home")
        if a.owner_id:
            q = q.where(Membership.user_id != a.owner_id)
        members += list((await session.execute(q.order_by(Membership.user_id))).scalars())
    if a.shared_all:  # everybody whose group has a share of it (D18)
        from . import shared  # builds on this module

        caps = shared.effective(a.shared_caps or {}, await shared.live_groups(session))
        q = select(Membership.user_id).where(
            Membership.group_id.in_([g for g, cap in caps.items() if cap > 0]), Membership.kind == "home"
        )
        members += list((await session.execute(q.order_by(Membership.user_id))).scalars())
    for uid in members:
        await tenancy.notify(session, uid, AppEventType.ACCOUNT_CHANGED, payload)


async def _set_status(deps: Deps, session: AsyncSession, a: Account, status: str) -> None:
    if a.status == status:
        return
    a.status = status
    await notify_status(session, a)
    if a.deployment_id:
        try:
            await deployments.update(
                session, deps.litellm, a.deployment_id, deployments.state_body(a.deployment_id, {"kc_status": status})
            )
        except (LiteLLMError, OSError) as e:  # display only; the reconcile repairs it
            log.warning("kc_status write failed for %s: %s", a.id, e)


async def refresh_account(deps: Deps, account_id: uuid.UUID, requested_at: float | None = None) -> Outcome:
    async with deps.refresh_slots:
        return await _refresh(deps, account_id, requested_at)


def _version(c: AccountCredential | None) -> tuple[Any, ...]:
    return (c.ciphertext, c.access_expires_at, c.refresh_failures) if c else ()


async def _refresh(deps: Deps, account_id: uuid.UUID, requested_at: float | None) -> Outcome:
    async with deps.sessions() as session:
        seen = _version(await session.get(AccountCredential, account_id))
    try:
        async with deps.sessions() as session, session.begin():
            cred = await _lock(session, account_id)
            a = await session.get(Account, account_id)
            if cred is None or a is None or a.status in NOT_REFRESHED:
                return "skipped"
            d = await definitions.active(session, a.provider_id)
            if d is None or d.login == "api_key":
                return "skipped"
            if _version(cred) != seen or (
                requested_at is not None and cred.last_refresh_at and cred.last_refresh_at.timestamp() >= requested_at
            ):
                return "fresh"  # another worker refreshed while this job waited for the lock
            if await _adopt_pending(deps, session, a, cred, d):
                return "recovered"
            now = deps.now()
            secret = deps.ring.open_json(cred.ciphertext, cred.key_id)
            try:
                new = await _call_provider(deps, d, secret)
            except oauth.ProviderError as e:
                return await _failed(deps, session, a, cred, e, now)
            if d.exchange is None:
                await _write_pending(deps, a.id, new.payload)
            _store(deps, d, cred, new, now)
            await _backfill_email(deps, d, a, secret, new)
            await session.execute(delete(PendingRefresh).where(PendingRefresh.account_id == a.id))
            await _push(deps, session, a, cred, new)
            if a.status == "refresh_failing" and cred.deployment_synced:
                await _set_status(deps, session, a, "active")
            await session.flush()
            await store.mirror(deps.redis, a, cred)
            return "refreshed"
    except DBAPIError as e:
        if "lock" in str(e.orig).lower() or "LockNotAvailable" in type(e.orig).__name__:
            log.info("refresh of %s dropped: lock wait over %d s", account_id, LOCK_TIMEOUT_S)
            return "dropped"
        raise


async def _adopt_pending(deps: Deps, session: AsyncSession, a: Account, cred: AccountCredential, d: Definition) -> bool:
    """A pending pair left by a crash is newer than the stored one: make it the stored pair, no provider call."""
    p = await session.get(PendingRefresh, a.id)
    if p is None:
        return False
    payload = deps.ring.open_json(p.ciphertext, p.key_id)
    now = deps.now()
    life = d.refresh.default_access_lifetime_s
    new = NewToken(payload, payload["access"], now + life, None)
    _store(deps, d, cred, new, now)
    cred.issued_at = p.created_at  # the pair was issued when the provider answered
    if p.created_at:
        cred.access_expires_at = _dt(p.created_at.timestamp() + life)
    await session.delete(p)
    await _push(deps, session, a, cred, new)
    if a.status == "refresh_failing":
        await _set_status(deps, session, a, "active")
    await session.flush()
    await store.mirror(deps.redis, a, cred)
    return True


async def _failed(
    deps: Deps, session: AsyncSession, a: Account, cred: AccountCredential, e: oauth.ProviderError, now: float
) -> Outcome:
    cred.last_error = e.kind
    if e.kind == "invalid_grant":
        cred.next_refresh_at = None
        await _set_status(deps, session, a, "needs_login")
        await _notice(session, a, AppEventType.LOGIN_NEEDED, {}, f"login.needed:{a.id}:{int(now)}")
        await session.flush()
        await store.mirror(deps.redis, a, cred)
        return "needs_login"
    cred.refresh_failures += 1
    if cred.first_failure_at is None:
        cred.first_failure_at = _dt(now)
    cred.next_refresh_at = _dt(now + schedule.backoff_s(cred.refresh_failures))
    if e.kind == "invalid_client":
        deps.alerts.append(f"invalid_client:{a.provider_id}")
        log.error("operator alert: invalid_client refreshing provider %s", a.provider_id)
    await evaluate_failing(deps, session, a, cred, now)
    await session.flush()
    await store.mirror(deps.redis, a, cred)
    return "retry"


async def evaluate_failing(deps: Deps, session: AsyncSession, a: Account, cred: AccountCredential, now: float) -> None:
    """Enter "refresh failing" (and notify once per entry) when the rule holds."""
    exp = cred.access_expires_at.timestamp() if cred.access_expires_at else None
    first = cred.first_failure_at.timestamp() if cred.first_failure_at else None
    if a.status == "active" and schedule.refresh_failing(now, cred.refresh_failures, first, exp):
        await _set_status(deps, session, a, "refresh_failing")
        await _notice(session, a, AppEventType.LOGIN_REFRESH_FAILING, {}, f"login.refresh_failing:{a.id}:{int(now)}")


async def check_expiry(deps: Deps, account_id: uuid.UUID) -> bool:
    """Hourly "expiring soon" check; once per known refresh-token expiry. True when a notice was sent."""
    async with deps.sessions() as session, session.begin():
        cred = await session.get(AccountCredential, account_id, with_for_update=True)
        a = await session.get(Account, account_id)
        if cred is None or a is None or a.status in NOT_REFRESHED:
            return False
        exp = cred.refresh_expires_at.timestamp() if cred.refresh_expires_at else None
        sent = cred.expiry_notified_for.timestamp() if cred.expiry_notified_for else None
        if not schedule.expiring_soon(deps.now(), exp, sent):
            return False
        cred.expiry_notified_for = cred.refresh_expires_at
        await _notice(
            session,
            a,
            AppEventType.LOGIN_EXPIRING,
            {"expires_ms": store.ms(cred.refresh_expires_at)},
            f"login.expiring:{a.id}:{int(exp or 0)}",
        )
        return True


# ---------------------------------------------------------------- unsynced deployment writes (6.57)
async def push_unsynced(deps: Deps, account_id: uuid.UUID) -> None:
    """Retry a failed token write when due (30 s doubling to 15 min). Between retries the account turns
    "refresh failing" once the token the gateway still holds (the mirror's `token_expires_ms`) expired."""
    exchange = False
    async with deps.sessions() as session, session.begin():
        cred = await session.get(AccountCredential, account_id, with_for_update=True)
        a = await session.get(Account, account_id)
        if cred is None or a is None or cred.deployment_synced or a.status in NOT_REFRESHED:
            return
        now = deps.now()
        d = await definitions.active(session, a.provider_id)
        if d is None:
            return
        if cred.next_refresh_at is not None and cred.next_refresh_at.timestamp() > now:
            pass  # not due: only the expiry check below
        elif d.exchange is not None:
            exchange = True  # Copilot: the deployment's token is not stored; exchange again below
        else:
            secret = deps.ring.open_json(cred.ciphertext, cred.key_id)
            exp = cred.access_expires_at.timestamp() if cred.access_expires_at else 0.0
            await _push(deps, session, a, cred, NewToken(secret, secret.get("access") or secret["api_key"], exp, None))
            if cred.deployment_synced:
                cred.refresh_failures, cred.first_failure_at, cred.last_error = 0, None, None
                iv = schedule.keepalive_interval(d.refresh.min_interval_s, d.refresh.refresh_token_lifetime_s)
                cred.next_refresh_at = _dt(now + schedule.jittered(iv)) if iv else None
                if a.status == "refresh_failing":
                    await _set_status(deps, session, a, "active")
        if not cred.deployment_synced:
            held = int(await deps.redis.hget(keys.account(account_id=str(a.id)), "token_expires_ms") or 0)
            if a.status == "active" and held and now * 1000 >= held:
                await _set_status(deps, session, a, "refresh_failing")
                await _notice(session, a, AppEventType.LOGIN_REFRESH_FAILING, {}, f"login.refresh_failing:{a.id}")
        await session.flush()
        await store.mirror(deps.redis, a, cred)
    if exchange:
        await refresh_account(deps, account_id)


async def push_unsynced_due(deps: Deps) -> int:
    """One pass over accounts whose last token write failed; returns how many were looked at."""
    async with deps.sessions() as session:
        q = select(AccountCredential.account_id).where(AccountCredential.deployment_synced.is_(False))
        ids = list((await session.execute(q)).scalars())
    for aid in ids:
        await push_unsynced(deps, aid)
    return len(ids)


# ---------------------------------------------------------------- frozen entry point (architecture 3)
_jobs: set[asyncio.Task[Outcome]] = set()


def request_refresh(account_id: uuid.UUID, reason: str) -> None:
    """Background refresh, called by the signal-stream consumer (provider 401, expired token seen).
    Never blocks the caller; the plugin already throttles asks to one per account per 60 s."""
    from . import service

    deps = service.get()
    log.info("refresh requested for %s (%s)", account_id, reason)
    task = asyncio.get_running_loop().create_task(refresh_account(deps, account_id, deps.now()))
    _jobs.add(task)
    task.add_done_callback(_jobs.discard)
