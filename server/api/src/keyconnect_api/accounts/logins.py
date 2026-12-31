"""Server-run provider logins and account creation (subscription-accounts, D6, D15).

Browser logins: S256 PKCE, the verifier and state sealed in `pending_logins`, `state` bound to the user
and the login, single use (row lock + `used_at`), 10 minutes from the start. Device-code logins (RFC
8628) are polled by the server. At most 3 pending logins per user, device code included. A completed
login yields the provider account id; a new account with an id already connected anywhere gets the one
generic answer (audited, 5 per rolling hour, then 429).
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

from keyconnect_plugin.ledger import keys
from keyconnect_plugin.quota import DOLLAR_PLANS, PERCENT_PLANS
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Account, AccountCredential, Group, PendingLogin, User
from ..errors import Code, KeyConnectError
from ..litellm_admin.client import LiteLLMError
from . import (
    allowlist,
    connect_form,
    definitions,
    deployments,
    keycheck,
    naming,
    oauth,
    plans,
    quota,
    refresh,
    route_settings,
    schedule,
    scope,
    store,
)
from .definitions import Definition
from .service import Deps

PLAN_CHECK_S = 10  # a slow usage endpoint does not hold up the connect
GROUP_LIMIT_PCT = 100  # a group account's limit for its group (D24), settable down to 10%
SHARED_PLANS = DOLLAR_PLANS | PERCENT_PLANS  # a per-group cap is a share of the weekly budget or of the limit windows
log = logging.getLogger("keyconnect.accounts")

LOGIN_TTL_S = 600
MAX_PENDING = 3
DUP_PER_HOUR = 5
DUPLICATE = "This account can't be connected here"
DIFFERENT = "This is a different account; connect it as a new account"
CODE_EXPIRED = "The code expired, start again"
DENIED = "Sign-in was denied"
FAILED = "Sign-in did not finish. Try again."
CLOSED = "This sign-in is no longer open. Start again."
NO_ANSWER = "Nobody answers at this address. Check the API base."
NOT_YOURS = "Someone else started this sign-in. Start your own on the website."


@dataclass(frozen=True)
class Started:
    login_id: uuid.UUID
    kind: str  # browser|device
    authorize_url: str | None = None
    loopback_port: int | None = None
    redirect_path: str | None = None
    verification_uri: str | None = None
    user_code: str | None = None
    interval_s: int | None = None
    expires_in_s: int | None = None


@dataclass(frozen=True)
class Status:
    login_id: uuid.UUID
    status: str
    account_id: uuid.UUID | None
    message: str | None
    authorize_url: str | None = None
    account_label: str | None = None  # done: the connected account's name and email (the owner's own login)
    account_email: str | None = None


@dataclass(frozen=True)
class PageLogin:
    """A browser login started on a page (web client, plugin), for the desktop app that catches its redirect (D32)."""

    started: Started
    provider_name: str
    account_name: str
    group_name: str | None  # None: shared with all groups
    sign_in_again: bool


def _bad(message: str, status: int = 400, code: Code = Code.BAD_REQUEST) -> KeyConnectError:
    return KeyConnectError(status, code, message)


def _dt(t: float) -> datetime:
    return datetime.fromtimestamp(t, UTC)


def validate_budget(d: Definition, weekly_budget_usd: Any) -> int | None:
    """Budget: whole dollars 1..100,000, required for dollar plans (G11). No fee at connect: it comes from the
    detected plan (`plans`); a fee an older app still sends is ignored."""
    budget = None
    if d.needs_weekly_budget:
        if weekly_budget_usd is None or isinstance(weekly_budget_usd, bool):
            raise _bad("Enter a weekly budget in whole dollars from $1 to $100,000.")
        try:
            b = Decimal(str(weekly_budget_usd))
        except ArithmeticError as e:
            raise _bad("Enter a weekly budget in whole dollars from $1 to $100,000.") from e
        if b != b.to_integral_value() or not 1 <= b <= 100_000:
            raise _bad("Enter a weekly budget in whole dollars from $1 to $100,000.")
        budget = int(b)
    return budget


async def _definition(session: AsyncSession, provider_id: str) -> Definition:
    d = await definitions.active(session, provider_id)
    if d is None:
        raise _bad("This provider can't be connected.", 404, Code.NOT_FOUND)
    return d


async def _pending_count(session: AsyncSession, user_id: str, now: datetime) -> int:
    q = select(func.count()).where(
        PendingLogin.user_id == user_id, PendingLogin.status == "pending", PendingLogin.expires_at > now
    )
    return int((await session.execute(q)).scalar_one())


# ---------------------------------------------------------------- start
async def start(
    deps: Deps,
    user_id: "str | scope.Actor",
    group_id: str,
    provider_id: str,
    account_id: uuid.UUID | None = None,
    fee_usd: Decimal | None = None,  # ignored (older apps): the fee comes from the detected plan
    use_device_code: bool = False,
    label: str | None = None,
    for_group: str | None = None,
    shared: dict[str, Any] | None = None,
) -> Started:
    """`user_id` may be a `scope.Actor`: re-login of a group account by its group's admins, or `for_group` = a new
    group account of that group (D24; 403 unless realm admin or that group's admin). `shared`: options of a new
    sign-in shared with all groups (D30, `shared.start_login`; realm admins only)."""
    now = deps.now()
    who = scope.actor(user_id)
    user_id = who.user_id
    if for_group is not None:
        scope.check_group(who, for_group)
        group_id = for_group
    if shared is not None:
        scope.check_realm_admin(who)
    owner = None if for_group is not None or shared is not None else user_id
    name = None if label is None else naming.clean(label)
    async with deps.sessions() as session, session.begin():
        d = await _definition(session, provider_id)
        if d.login == "api_key":
            raise _bad("This provider connects with an API key.")
        if use_device_code and d.login == "browser" and not d.device_code_fallback:
            raise _bad("This provider has no device-code sign-in.")
        if account_id is not None:
            acc = scope.check_account(who, await store.load(session, account_id), gone=store.GONE)
            if acc.provider_id != provider_id:
                raise _bad("Account not found", 404, Code.NOT_FOUND)
        # one user's starts are serialized so the 3-pending limit holds under parallel calls
        await session.execute(select(User.id).where(User.id == user_id).with_for_update())
        if await _pending_count(session, user_id, _dt(now)) >= MAX_PENDING:
            raise _bad("You already have 3 sign-ins in progress. Finish or cancel one first.", 409, Code.CONFLICT)
        if name is not None:
            await naming.check_free(session, owner, name, group_id=group_id if shared is None else None)
        options: dict[str, Any] = {"group_id": group_id} if shared is None else {**shared, "shared_all": True}
        if owner is None and shared is None:
            options["group_account"] = True
        if who.source != "app":
            options["source"] = who.source
        if name is not None:
            options["label"] = name
        login = PendingLogin(
            id=uuid.uuid4(),
            user_id=user_id,
            provider_id=d.id,
            provider_version=d.version,
            account_id=account_id,
            options=options,
        )
        if d.login == "browser" and not use_device_code:
            assert d.oauth is not None
            verifier, challenge = oauth.pkce_pair()
            state = oauth.new_state()
            login.kind, login.state_hash = "pkce", oauth.state_hash(state)
            login.secret_blob, login.key_id = deps.ring.seal_json({"verifier": verifier, "state": state})
            login.redirect_uri = oauth.redirect_uri(d)
            login.expires_at = _dt(now + LOGIN_TTL_S)
            session.add(login)
            return Started(
                login.id,
                "browser",
                oauth.authorize_url(d, state, challenge),
                d.oauth.loopback.port,
                d.oauth.loopback.path,
            )
        ds = await deps.provider.device_start(d)  # device login, or a browser login's device-code fallback
        login.kind = "device"
        login.secret_blob, login.key_id = deps.ring.seal_json(
            {"device_code": ds.device_code, "user_code": ds.user_code, "verification_uri": ds.verification_uri}
        )
        login.poll_interval_s = ds.interval_s
        login.expires_at = _dt(now + ds.expires_in_s)
        session.add(login)
    return Started(
        login.id,
        "device",
        verification_uri=ds.verification_uri,
        user_code=ds.user_code,
        interval_s=ds.interval_s,
        expires_in_s=ds.expires_in_s,
    )


async def _own_login(session: AsyncSession, user_id: str, login_id: uuid.UUID, lock: bool = False) -> PendingLogin:
    q = select(PendingLogin).where(PendingLogin.id == login_id)
    if lock:
        q = q.with_for_update()
    login = (await session.execute(q)).scalar_one_or_none()
    if login is None or login.user_id != user_id:
        raise _bad("Sign-in not found", 404, Code.NOT_FOUND)
    return login


def _status(deps: Deps, login: PendingLogin, now: float, d: Definition | None = None) -> Status:
    st = login.status
    if st == "pending" and login.expires_at.timestamp() <= now:
        st = "expired"
    msg = (login.options or {}).get("message")
    if st == "expired" and msg is None:
        msg = CODE_EXPIRED if login.kind == "device" else "This sign-in expired. Start again."
    url = None
    if st == "pending" and login.kind == "pkce" and d is not None:
        secret = deps.ring.open_json(login.secret_blob, login.key_id)
        url = oauth.authorize_url(d, secret["state"], oauth.challenge_of(secret["verifier"]))
    opts = login.options or {}
    done = st == "done"
    return Status(
        login.id,
        st,
        login.result_account_id,
        msg,
        url,
        opts.get("account_label") if done else None,
        opts.get("account_email") if done else None,
    )


async def status(deps: Deps, user_id: str, login_id: uuid.UUID) -> Status:
    """Also "Reopen browser": a pending browser login returns its identical authorize URL."""
    async with deps.sessions() as session:
        login = await _own_login(session, user_id, login_id)
        d = await definitions.active(session, login.provider_id)
        return _status(deps, login, deps.now(), d)


async def cancel(deps: Deps, user_id: str, login_id: uuid.UUID) -> None:
    async with deps.sessions() as session, session.begin():
        login = await _own_login(session, user_id, login_id, lock=True)
        if login.status == "pending":
            login.status = "cancelled"


# ---------------------------------------------------------------- started on a page, finished in the app (D32)
def app_url(st: Started, origin: str) -> str | None:
    """`keyconnect://signin?server=<origin>&login=<id>` for a browser login. `origin` is `settings.origin` (the
    configured public address, never the request's); no token, code or state in it."""
    if st.kind != "browser":
        return None
    return f"keyconnect://signin?{urlencode({'server': origin, 'login': str(st.login_id)})}"


def _from_page(login: PendingLogin) -> bool:
    return bool((login.options or {}).get("source"))  # `start` keeps every source but the app's own


async def _check_scope(session: AsyncSession, who: scope.Actor, login: PendingLogin) -> Account | None:
    """The person still may change what this sign-in connects (roles are read on every request): else 403 or 404."""
    if login.account_id is not None:
        return scope.check_account(who, await store.load(session, login.account_id), gone=store.GONE)
    if login.options.get("shared_all"):
        scope.check_realm_admin(who)
    else:
        scope.check_group(who, login.options.get("group_id"))
    return None


async def page_login(deps: Deps, who: scope.Actor, login_id: uuid.UUID) -> PageLogin:
    """What a `keyconnect://signin` link names, for the app's confirmation. Somebody else's login: 403, before any
    provider page opens (login CSRF). A login the app started itself is not one of these: 404."""
    async with deps.sessions() as session:
        login = await session.get(PendingLogin, login_id)
        if login is None or not _from_page(login):
            raise _bad("Sign-in not found", 404, Code.NOT_FOUND)
        if login.user_id != who.user_id:
            log.warning("sign-in link of %s opened by %s: refused", login.user_id, who.user_id)
            raise _bad(NOT_YOURS, 403, Code.FORBIDDEN)
        account = await _check_scope(session, who, login)
        d = await _definition(session, login.provider_id)
        st = _status(deps, login, deps.now(), d)
        if st.authorize_url is None or login.used_at is not None or d.oauth is None:
            raise _bad(CLOSED, 409, Code.CONFLICT)
        everyone = account.shared_all if account else bool(login.options.get("shared_all"))
        group_id = account.group_id if account else login.options.get("group_id")
        group = None if everyone else await session.get(Group, group_id)
        name = account.label if account else login.options.get("label")
        return PageLogin(
            Started(login.id, "browser", st.authorize_url, d.oauth.loopback.port, d.oauth.loopback.path),
            d.name,
            name or (f"{d.name} (shared)" if everyone else d.name),
            group.name if group else None,
            account is not None,
        )


async def finish_from_app(deps: Deps, who: scope.Actor, login_id: uuid.UUID, redirect_url: str) -> Status:
    async with deps.sessions() as session:
        login = await _own_login(session, who.user_id, login_id)
        if _from_page(login):
            await _check_scope(session, who, login)
    return await finish_redirect(deps, who.user_id, login_id, redirect_url)


# ---------------------------------------------------------------- finish (browser)
async def finish_redirect(deps: Deps, user_id: str, login_id: uuid.UUID, redirect_url: str) -> Status:
    async with deps.sessions() as session, session.begin():
        login = await _own_login(session, user_id, login_id, lock=True)
        now = deps.now()
        if login.kind != "pkce" or login.status != "pending" or login.used_at is not None:
            raise _bad(CLOSED, 409, Code.CONFLICT)
        if login.expires_at.timestamp() <= now:
            login.status = "expired"
            return _status(deps, login, now)
        d = await _definition(session, login.provider_id)
        try:
            code, state, err = oauth.check_redirect(d, redirect_url)
        except oauth.RedirectRejected as e:
            raise _bad("This redirect does not belong to this sign-in.") from e
        if oauth.state_hash(state) != login.state_hash:
            raise _bad("This redirect does not belong to this sign-in.")
        login.used_at = _dt(now)
        if err or not code:
            login.status = "denied"
            login.options = {**login.options, "message": DENIED}
            return _status(deps, login, now)
        secret = deps.ring.open_json(login.secret_blob, login.key_id)
        try:
            tokens = await deps.provider.exchange_code(d, code, secret["verifier"], state)
        except oauth.ProviderError as e:
            log.warning("code exchange failed for %s: %s", d.id, e.kind)
            login.status = "failed"
            login.options = {**login.options, "message": FAILED}
            return _status(deps, login, now)
        await complete(deps, session, d, login, tokens)
        result = _status(deps, login, now)
    _raise_if_rate_limited(login)
    if login.status == "done" and login.result_account_id:
        await quota.first_reading(deps, login.result_account_id)
    return result


def _raise_if_rate_limited(login: PendingLogin) -> None:
    retry = (login.options or {}).get("retry_after")
    if retry:
        raise KeyConnectError(
            429, Code.RATE_LIMITED, "Too many attempts. Try again later.", {"Retry-After": str(retry)}
        )


# ---------------------------------------------------------------- device polling
async def poll_once(deps: Deps, login_id: uuid.UUID) -> float | None:
    """One poll of a device-code login. Returns seconds until the next poll, or None when finished."""
    async with deps.sessions() as session, session.begin():
        login = (
            await session.execute(select(PendingLogin).where(PendingLogin.id == login_id).with_for_update())
        ).scalar_one_or_none()
        if login is None or login.status != "pending":
            return None
        now = deps.now()
        if login.expires_at.timestamp() <= now:
            login.status = "expired"
            login.options = {**login.options, "message": CODE_EXPIRED}
            return None
        d = await _definition(session, login.provider_id)
        secret = deps.ring.open_json(login.secret_blob, login.key_id)
        interval = float(login.poll_interval_s or 5)
        try:
            p = await deps.provider.device_poll(d, secret["device_code"])
        except oauth.ProviderError as e:
            log.info("device poll error for %s: %s", d.id, e.kind)
            return interval
        if p.status == "pending":
            return interval
        if p.status == "slow_down":
            login.poll_interval_s = int(p.interval_s or interval + 5)
            if login.poll_interval_s < interval + 5:
                login.poll_interval_s = int(interval + 5)
            return float(login.poll_interval_s)
        if p.status in ("expired", "denied"):
            login.status = p.status
            login.options = {**login.options, "message": CODE_EXPIRED if p.status == "expired" else DENIED}
            return None
        assert p.tokens is not None
        login.used_at = _dt(now)
        await complete(deps, session, d, login, p.tokens)
    if login.status == "done" and login.result_account_id:
        await quota.first_reading(deps, login.result_account_id)
    return None


async def run_device_login(deps: Deps, login_id: uuid.UUID, sleep: Any = asyncio.sleep) -> None:
    delay = await _first_interval(deps, login_id)
    while delay is not None:
        await sleep(delay)
        delay = await poll_once(deps, login_id)


async def _first_interval(deps: Deps, login_id: uuid.UUID) -> float | None:
    async with deps.sessions() as session:
        login = await session.get(PendingLogin, login_id)
        return float(login.poll_interval_s or 5) if login and login.status == "pending" else None


_pollers: set[asyncio.Task[None]] = set()


def spawn_device_poller(deps: Deps, login_id: uuid.UUID) -> None:
    task = asyncio.create_task(run_device_login(deps, login_id), name=f"device-login-{login_id}")
    _pollers.add(task)
    task.add_done_callback(_pollers.discard)


# ---------------------------------------------------------------- completion
def _fail(login: PendingLogin, message: str) -> None:
    login.status = "failed"
    login.options = {**login.options, "message": message}


async def _dup_attempt(deps: Deps, session: AsyncSession, user_id: str, d: Definition) -> int | None:
    """One duplicate attempt, audited; the Retry-After seconds when it is the 6th within a rolling hour (G6)."""
    now_ms = int(deps.now() * 1000)
    k = keys.api_dup_attempts(user_id=user_id)
    await deps.redis.zremrangebyscore(k, 0, now_ms - 3_600_000)
    recent = await deps.redis.zcard(k)
    audit.record(
        session,
        actor=user_id,
        action="account.duplicate",
        source="app",
        object_type="provider",
        object_id=d.id,
        after={"rate_limited": recent >= DUP_PER_HOUR},
    )
    if recent >= DUP_PER_HOUR:
        oldest = await deps.redis.zrange(k, 0, 0, withscores=True)
        return max(1, int((float(oldest[0][1]) + 3_600_000 - now_ms) / 1000)) if oldest else 3600
    await deps.redis.zadd(k, {f"{now_ms}-{uuid.uuid4().hex[:6]}": now_ms})
    await deps.redis.expire(k, 3600)
    return None


async def _duplicate(
    deps: Deps, session: AsyncSession, login: PendingLogin, d: Definition, message: str = DUPLICATE
) -> None:
    """Generic answer (the owner's own account: named), audited; the 6th within a rolling hour is HTTP 429 (G6)."""
    retry = await _dup_attempt(deps, session, login.user_id, d)
    _fail(login, message)
    if retry:
        login.options = {**login.options, "retry_after": retry}  # 429 raised after the audit row commits


async def _credential_for(
    deps: Deps, d: Definition, t: oauth.TokenSet
) -> tuple[dict[str, Any], str, float | None, str | None]:
    """(sealed payload, deployment key, access expiry, api_base). Copilot seals only the GitHub token; the
    short-lived Copilot token lives only in the deployment (6.31: the GitHub ciphertext never changes)."""
    now = deps.now()
    if d.exchange is not None:
        ex = await deps.provider.exchange(d, t.access)
        return {"refresh": t.access}, ex.token, ex.expires_at, ex.api_base
    life = t.expires_in or d.refresh.default_access_lifetime_s
    return {"access": t.access, "refresh": t.refresh}, t.access, now + life, None


async def complete(deps: Deps, session: AsyncSession, d: Definition, login: PendingLogin, t: oauth.TokenSet) -> None:
    """Login finished at the provider: re-login or a new account. Marks the login done/failed."""
    try:
        provider_account_id, email = await deps.provider.identity(d, t)
        payload, deploy_key, expires_at, api_base = await _credential_for(deps, d, t)
    except oauth.ProviderError as e:
        log.warning("login completion failed for %s: %s", d.id, e.kind)
        _fail(login, FAILED)
        return
    shared_all = bool(login.options.get("shared_all"))
    if shared_all and login.user_id not in await scope.realm_admins(session):  # the role was lost meanwhile
        _fail(login, FAILED)
        return
    if login.account_id is not None:
        await _relogin(deps, session, d, login, provider_account_id, payload, deploy_key, expires_at, t, email)
        return
    owner = None if login.options.get("group_account") or shared_all else login.user_id
    if owner is not None:
        await _retire_removed(deps, session, d, owner, provider_account_id)
    taken = await _taken(session, d, provider_account_id)
    if taken is not None:
        if taken[0] == login.user_id and email:  # connected before emails were stored: fill it in now
            await session.execute(
                update(Account)
                .where(Account.id == taken[2], Account.provider_email.is_(None))
                .values(provider_email=email)
            )
        await _duplicate(deps, session, login, d, _dup_message(d, login.user_id, taken, email))
        return
    plan_name, fee = await plans.detect(deps, d, t.access, t.raw.get("id_token"))
    group_id = login.options.get("group_id")
    await naming.lock_owner(session, owner, group_id)
    label = await naming.free(
        session, owner, login.options.get("label") or (f"{d.name} (shared)" if shared_all else d.name), group_id
    )
    try:
        async with session.begin_nested():
            acc = await create_account(
                deps,
                session,
                d,
                owner_id=owner,
                managed_by=None if owner else login.user_id,
                source=login.options.get("source", "app"),
                group_id=group_id,
                provider_account_id=provider_account_id,
                payload=payload,
                deploy_key=deploy_key,
                expires_at=expires_at,
                refresh_lifetime_s=_refresh_lifetime(d, t),
                api_base=api_base,
                fee_usd=fee,
                budget=None,
                label=label,
                plan_name=plan_name,
                shared_all=shared_all,
                audit_extra={"terms_confirmed": True} if shared_all else None,
            )
            acc.provider_email = email
            if login.options.get("group_cap_pct") is not None:
                acc.shared_caps = {"*": login.options["group_cap_pct"]}
    except IntegrityError:  # the same provider account finished at the same moment elsewhere
        await _duplicate(deps, session, login, d)
        return
    except LiteLLMError as e:
        log.warning("deployment create failed: %s", e.status)
        _fail(login, FAILED)
        return
    if shared_all:
        from .shared import mirror_caps  # `shared` builds on this module

        await session.flush()
        await mirror_caps(session, deps.redis)
    _done(login, acc)


def _done(login: PendingLogin, acc: Account) -> None:
    """Done, with the account's name and email for the owner's "Connected as '<name>'" (app and browser page)."""
    login.status, login.result_account_id = "done", acc.id
    login.options = {**login.options, "account_label": acc.label, "account_email": acc.provider_email}


async def _retire_removed(
    deps: Deps, session: AsyncSession, d: Definition, user_id: str, provider_account_id: str
) -> None:
    """The owner reconnects an account an admin removed: a new start (G26), the removed row becomes history."""
    q = select(Account).where(
        Account.family == d.family,
        Account.provider_account_id == provider_account_id,
        Account.owner_id == user_id,
        Account.status == "removed",
    )
    for old in (await session.execute(q.with_for_update())).scalars():
        old.status = "disconnected"
        if (cred := await session.get(AccountCredential, old.id)) is not None:
            await session.delete(cred)
        await session.flush()
        await store.mirror(deps.redis, old, None)


async def _taken(
    session: AsyncSession, d: Definition, provider_account_id: str
) -> tuple[str | None, str, uuid.UUID] | None:
    """(owner (None: a group or shared account), label, id) of the live account with this provider identity, if any."""
    q = select(Account.owner_id, Account.label, Account.id).where(
        Account.family == d.family,
        Account.provider_account_id == provider_account_id,
        Account.status.notin_(store.GONE),
    )
    row = (await session.execute(q.limit(1))).first()
    return None if row is None else (row[0], row[1], row[2])


def _dup_message(d: Definition, user_id: str, taken: tuple[str | None, str, uuid.UUID], who: str | None = None) -> str:
    """The owner's own account is named with the email this login returned (and the sign-out hint); someone
    else's stays generic (G6)."""
    owner, label, _ = taken
    return naming.same_identity(d, label, who) if owner == user_id else DUPLICATE


def _refresh_lifetime(d: Definition, t: oauth.TokenSet) -> int | None:
    v = t.raw.get("refresh_token_expires_in")
    return int(v) if v else d.refresh.refresh_token_lifetime_s


async def create_account(
    deps: Deps,
    session: AsyncSession,
    d: Definition,
    *,
    owner_id: str | None,
    group_id: str | None,
    provider_account_id: str,
    payload: dict[str, Any],
    deploy_key: str,
    expires_at: float | None,
    refresh_lifetime_s: int | None,
    api_base: str | None,
    fee_usd: Decimal | None,
    budget: int | None,
    extra: dict[str, str] | None = None,
    initial: tuple[list[str], str | None] | None = None,
    label: str | None = None,
    plan_name: str = "",
    managed_by: str | None = None,
    source: str = "app",
    shared_all: bool = False,
    audit_extra: dict[str, Any] | None = None,
) -> Account:
    """`owner_id` None = a group account (D24): `managed_by` connected it; shared with its group at 100% at once.
    `shared_all`: a provider shared with all groups (D18), no owner and no group, capped per group instead."""
    now = deps.now()
    group_account = owner_id is None and not shared_all
    aid = uuid.uuid4()
    dep_id = deployments.deployment_id(str(aid))
    models, etag = initial or await allowlist.initial(deps, d, deploy_key)  # routable at once, no restart (6.13)
    acc = Account(
        id=aid,
        owner_id=owner_id,
        group_id=group_id,
        managed_by=managed_by,
        shared_all=shared_all,
        provider_id=d.id,
        provider_version=d.version,
        family=d.family,
        plan=d.plan,
        label=label or d.name,
        provider_account_id=provider_account_id,
        status="active",
        deployment_id=dep_id,
        models=models,
        models_etag=etag,
        models_checked_at=_dt(now),
        weekly_budget_usd=budget,
        subscription_fee_usd=fee_usd,
        plan_name=plan_name,
        sharing_enabled=group_account,
        limit_pct=None
        if shared_all
        else GROUP_LIMIT_PCT
        if group_account
        else await store.default_limit(session, group_id, d.id, d.family, d.plan),
        leftovers_enabled=False,
    )
    blob, key_id = deps.ring.seal_json(payload)
    cred = AccountCredential(
        account_id=aid,
        ciphertext=blob,
        key_id=key_id,
        issued_at=_dt(now),
        last_refresh_at=_dt(now),
        access_expires_at=_dt(expires_at) if expires_at else None,
        refresh_expires_at=_dt(now + refresh_lifetime_s) if refresh_lifetime_s else None,
        next_refresh_at=_keepalive_at(d, now, refresh_lifetime_s),
    )
    session.add(acc)
    await session.flush()  # unique provider identity is checked here
    session.add(cred)
    await session.flush()
    info = deployments.model_info(
        dep_id=dep_id,
        account_id=str(aid),
        owner=owner_id,
        group=group_id,
        plan=d.plan,
        status="active",
        models=models,
        token_expires_ms=store.ms(cred.access_expires_at),
        label=acc.label,
        shared_all=shared_all,
    )
    stored = await route_settings.load(session, route_settings.ROUTE_KEY)
    route = route_settings.deployment_params(d, stored.get(d.id), deps.ring)
    body = deployments.new_body(d, deploy_key, info, api_base, extra, route)
    await deployments.create(session, deps.litellm, dep_id, body)
    await store.mirror(deps.redis, acc, cred)
    audit.record(
        session,
        actor=owner_id or managed_by or "keyconnect",
        action="account.connect",
        source=source,
        object_type="account",
        object_id=str(aid),
        group_id=group_id,
        after={
            "provider": d.id,
            "plan": d.plan,
            **({"group_account": True} if group_account else {}),
            **({"shared_all": True} if shared_all else {}),
            **(audit_extra or {}),
        },
    )
    return acc


def _keepalive_at(d: Definition, now: float, refresh_lifetime_s: int | None) -> datetime | None:
    iv = schedule.keepalive_interval(d.refresh.min_interval_s, refresh_lifetime_s)
    return _dt(now + schedule.jittered(iv)) if iv else None


async def _relogin(
    deps: Deps,
    session: AsyncSession,
    d: Definition,
    login: PendingLogin,
    provider_account_id: str,
    payload: dict[str, Any],
    deploy_key: str,
    expires_at: float | None,
    t: oauth.TokenSet,
    email: str | None = None,
) -> None:
    assert login.account_id is not None
    acc = await store.load(session, login.account_id, lock=True)
    if acc is None or acc.status in store.GONE:
        _fail(login, FAILED)
        return
    if acc.shared_all and login.user_id not in await scope.realm_admins(session):  # also from the app's own route
        _fail(login, FAILED)
        return
    if acc.provider_account_id != provider_account_id:
        _fail(login, DIFFERENT)
        return
    plans.apply(acc, *await plans.detect(deps, d, t.access, t.raw.get("id_token")))  # the plan may have changed
    acc.provider_email = email or acc.provider_email
    cred = await session.get(AccountCredential, acc.id, with_for_update=True)
    now = deps.now()
    blob, key_id = deps.ring.seal_json(payload)
    if cred is None:
        cred = AccountCredential(account_id=acc.id, ciphertext=blob, key_id=key_id)
        session.add(cred)
    cred.ciphertext, cred.key_id = blob, key_id
    cred.issued_at = cred.last_refresh_at = _dt(now)
    cred.access_expires_at = _dt(expires_at) if expires_at else None
    lifetime = d.refresh.refresh_token_lifetime_s
    cred.refresh_expires_at = _dt(now + lifetime) if lifetime else None
    cred.next_refresh_at = _keepalive_at(d, now, lifetime)
    cred.refresh_failures, cred.first_failure_at, cred.last_error = 0, None, None
    was = acc.status
    if acc.status in ("needs_login", "refresh_failing"):
        acc.status = "active"
    assert acc.deployment_id
    try:
        body = deployments.token_body(acc.deployment_id, deploy_key, store.ms(cred.access_expires_at))
        body["model_info"]["kc_status"] = acc.status
        await deployments.update(session, deps.litellm, acc.deployment_id, body)
        cred.deployment_synced = True
    except LiteLLMError:
        cred.deployment_synced = False
    await session.flush()
    await store.mirror(deps.redis, acc, cred)
    if was != acc.status:
        await refresh.notify_status(session, acc)
    if acc.shared_all:  # several realm admins keep it: the log says who did (D30)
        audit.record(
            session,
            actor=login.user_id,
            action="account.relogin",
            source=login.options.get("source", "app"),
            object_type="account",
            object_id=str(acc.id),
            before={"status": was},
            after={"status": acc.status},
        )
    _done(login, acc)


# ---------------------------------------------------------------- API-key accounts
async def connect_api_key(
    deps: Deps,
    user_id: "str | scope.Actor",
    group_id: str | None,
    provider_id: str,
    values: dict[str, Any],
    weekly_budget_usd: Any,
    fee_usd: Any,
    label: str | None = None,
    for_group: str | None = None,
    shared_all: bool = False,
    managed: bool = True,
) -> Account:
    """A pasted credential: the provider's form fields (one API key, or LiteLLM's credential params), checked with
    one cheap call through LiteLLM (`keycheck`), then one wildcard deployment like every API-key account.
    `for_group`: a group account of that group (D24; `user_id` a `scope.Actor`, 403 unless its admin).
    `shared_all`: a provider shared with all groups (D18; realm admins only, no group). `managed` False: nobody
    manages it (the settings file, `seed.py`)."""
    who = scope.actor(user_id)
    user_id = who.user_id
    if shared_all and for_group is not None:
        raise _bad("A provider shared with all groups belongs to no group.")
    if shared_all:
        scope.check_realm_admin(who)
        group_id = None
    if for_group is not None:
        scope.check_group(who, for_group)
        group_id = for_group
    owner = None if for_group is not None or shared_all else user_id
    async with deps.sessions() as session:
        d = await _definition(session, provider_id)
    if d.login != "api_key":
        raise _bad("This provider connects by signing in.")
    if shared_all and d.plan not in SHARED_PLANS:
        raise _bad("This provider has no budget or limit to share between groups.", 422)
    budget = validate_budget(d, weekly_budget_usd)  # `fee_usd` ignored (older apps)
    name = None if label is None else naming.clean(label)
    if name is not None:
        async with deps.sessions() as session:
            await naming.check_free(session, owner, name, group_id=group_id)
    try:
        c = await connect_form.check(d, values, deps.base_hosts(), deps.resolver)
    except connect_form.FormError as e:
        raise _bad(str(e)) from e
    key = c.params.get("api_key", "")
    extra = {k: v for k, v in c.params.items() if k != "api_key"}
    usage: dict[str, Any] | None = None  # asked already: the first reading needs no second request ({}: no answer)
    if not d.needs_weekly_budget:  # a plan's key (Z.ai): does it have a plan? A pay-per-use key would answer chats too
        try:
            usage = await asyncio.wait_for(quota.read_usage(deps, d, key), PLAN_CHECK_S) or {}
        except TimeoutError:
            usage = {}
        if quota.no_plan(d, usage):
            raise _bad("This key has no GLM Coding Plan. Connect it as Z.ai API instead.")
    try:
        initial = await allowlist.initial(deps, d, key, c.endpoint, extra.get("api_base"))  # what the account allows
    except allowlist.NotAModelApi as e:
        raise _bad("No model list at this address. Check the API base.") from e
    except oauth.ProviderError as e:
        raise _bad(f"These details were not accepted by {d.name}.") from e
    try:
        await keycheck.check(deps, d, key, extra, initial[0])
    except keycheck.NoAnswer as e:
        raise _bad(NO_ANSWER) from e
    except keycheck.NoCredit as e:
        raise _bad(f"{d.name} accepted the key but says it has no credit left. Add credit there and try again.") from e
    except keycheck.Rejected as e:
        one_key = [f.name for f in d.form if f.required] == ["api_key"] and not extra
        raise _bad(
            "This doesn't look like a key for this provider."
            if one_key
            else f"These details were not accepted by {d.name}."
        ) from e
    ident = connect_form.identity(d, c)  # the same credential can't be connected twice
    payload: dict[str, Any] = {"api_key": key}
    if extra:
        payload["params"] = extra
    if c.endpoint:
        payload["endpoint"] = c.endpoint
    async with deps.sessions() as session, session.begin():
        taken, acc = await _taken(session, d, ident), None
        if taken is not None:  # generic (the owner's own: named), audited, rate-limited like the OAuth path (D6)
            retry = await _dup_attempt(deps, session, user_id, d)
            message = _dup_message(d, user_id, taken)
        else:
            await naming.lock_owner(session, owner, group_id)
            try:
                acc = await create_account(
                    deps,
                    session,
                    d,
                    owner_id=owner,
                    managed_by=None if owner or not managed else user_id,
                    source=who.source,
                    shared_all=shared_all,
                    audit_extra={"terms_confirmed": True} if shared_all and not d.needs_weekly_budget else None,
                    group_id=group_id,
                    provider_account_id=ident,
                    payload=payload,
                    deploy_key=key,
                    expires_at=None,
                    refresh_lifetime_s=None,
                    api_base=None,
                    fee_usd=None,
                    budget=budget,
                    extra=extra,
                    initial=initial,
                    label=await naming.free(
                        session, owner, name or (f"{d.name} (shared)" if shared_all else d.name), group_id
                    ),
                )
            except LiteLLMError as e:
                raise _bad("The gateway did not accept the account. Try again.", 503, Code.UNAVAILABLE) from e
    if acc is not None:
        await quota.first_reading(deps, acc.id, usage)
        return acc
    if retry:  # raised after the audit row commits
        raise KeyConnectError(
            429, Code.RATE_LIMITED, "Too many attempts. Try again later.", {"Retry-After": str(retry)}
        )
    raise _bad(message, 409, Code.CONFLICT)
