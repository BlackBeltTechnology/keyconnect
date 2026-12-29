"""Group accounts for the admin routes (change group-admins-and-admin-plugin D24; subscription-accounts "Group accounts
managed by admins", "Admins sign group accounts in again"; group-administration "Group accounts page for group admins").

The backend under `/api/web/group/accounts` (group admins, own group) and the plugin's Accounts and providers page
(realm admins, any group). Every function checks the scope first (`scope.check_group`: 403 unless realm admin or that
group's admin) and only ever touches group accounts of that group (a personal account answers 404). Connect and sign
in reuse the personal-account paths (`logins.connect_api_key`, `logins.start` with `for_group`, `finish_redirect`),
so a group account is checked, sealed, deployed and mirrored exactly like any account; `scope` decides who may.

A login stays bound to the admin who started it (status, paste-the-address); the device-code poller finishes it on
the server. `update` changes the name, the limit for the group (10..100 in steps of 5) and pause; each change is
audited ("account.rename", "account.limit", "account.pause"/"account.resume") with the acting admin.
"""

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Account, AccountCredential, PendingLogin
from ..errors import Code, KeyConnectError
from ..litellm_admin.client import LiteLLMError
from . import deployments, logins, naming, refresh, scope, store, views
from . import disconnect as disconnect_mod
from .service import Deps

log = logging.getLogger(__name__)
LIMIT_MIN, LIMIT_MAX, LIMIT_STEP = 10, 100, 5
NEEDS_SIGN_IN = ("needs_login", "refresh_failing")


def _not_found() -> KeyConnectError:
    return KeyConnectError(404, Code.NOT_FOUND, "Account not found")


async def _group_account(
    session: AsyncSession, actor: scope.Actor, account_id: uuid.UUID, lock: bool = False
) -> Account:
    """A live group account the actor may change (403 for another group's, 404 for a personal or gone one)."""
    a = await store.load(session, account_id, lock=lock)
    if a is None or a.owner_id is not None or a.status in store.GONE:
        raise _not_found()
    if a.shared_all:  # D18: not a group account; realm admins change it in the plugin
        raise KeyConnectError(403, Code.FORBIDDEN, scope.NOT_REALM_ADMIN)
    scope.check_group(actor, a.group_id)
    return a


async def list_for_group(session: AsyncSession, actor: scope.Actor, group_id: str) -> list[dict[str, Any]]:
    """The group's group accounts as `views.own` rows (status, windows, `limit_pct`, bounds 10..100, `managed_by`),
    those needing a new sign-in first, then by name."""
    scope.check_group(actor, group_id)
    q = select(Account.id).where(
        Account.owner_id.is_(None), Account.group_id == group_id, Account.status.notin_(store.GONE)
    )
    ids = list((await session.execute(q)).scalars())
    rows = await views.own(session, actor.user_id, ids) if ids else []
    return sorted(rows, key=lambda r: (r["status"] not in NEEDS_SIGN_IN, r["label"].lower()))


async def add_api_key(
    deps: Deps,
    actor: scope.Actor,
    group_id: str,
    provider_id: str,
    values: dict[str, Any],
    weekly_budget_usd: int | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    """Connect a pasted key (the provider's form fields) as a group account; answers its `list_for_group` row.
    Errors as `POST /api/app/accounts` (400 form, 409 duplicate, 429, 503) plus 403 out of scope."""
    a = await logins.connect_api_key(
        deps, actor, group_id, provider_id, values, weekly_budget_usd, None, label=label, for_group=group_id
    )
    async with deps.sessions() as session:
        return (await views.own(session, actor.user_id, [a.id]))[0]


async def start_login(
    deps: Deps,
    actor: scope.Actor,
    group_id: str,
    provider_id: str,
    *,
    use_device_code: bool = False,
    label: str | None = None,
) -> logins.Started:
    """A new subscription login for the group: a device code where the provider has one (the poller finishes it),
    else the authorize URL whose final loopback address the admin pastes into `login_redirect`."""
    st = await logins.start(
        deps, actor, group_id, provider_id, None, None, use_device_code, label=label, for_group=group_id
    )
    if st.kind == "device":
        logins.spawn_device_poller(deps, st.login_id)
    return st


async def relogin(
    deps: Deps, actor: scope.Actor, account_id: uuid.UUID, *, use_device_code: bool = False
) -> logins.Started:
    """ "Sign in again" by any admin of the group; the first to finish clears it for all (the account's status)."""
    async with deps.sessions() as session:
        a = await _group_account(session, actor, account_id)
        group_id, provider_id = a.group_id or "", a.provider_id
    st = await logins.start(deps, actor, group_id, provider_id, account_id, None, use_device_code)
    if st.kind == "device":
        logins.spawn_device_poller(deps, st.login_id)
    return st


async def _check_login(deps: Deps, actor: scope.Actor, login_id: uuid.UUID) -> None:
    """The login is the actor's own (else 404 like any login) and, for a group, still in their scope (403)."""
    async with deps.sessions() as session:
        login = await session.get(PendingLogin, login_id)
        if login is None or login.user_id != actor.user_id or (login.options or {}).get("shared_all"):
            raise _not_found()
        group = (login.options or {}).get("group_id")
        if (login.options or {}).get("group_account") or login.account_id is not None:
            if login.account_id is not None:
                a = await store.load(session, login.account_id)
                if a is None or a.owner_id is not None:
                    raise _not_found()
                group = a.group_id
            scope.check_group(actor, group)
        else:
            raise _not_found()  # a personal login is not a group account's


async def login_status(deps: Deps, actor: scope.Actor, login_id: uuid.UUID) -> logins.Status:
    await _check_login(deps, actor, login_id)
    return await logins.status(deps, actor.user_id, login_id)


async def login_redirect(deps: Deps, actor: scope.Actor, login_id: uuid.UUID, redirect_url: str) -> logins.Status:
    """ "Paste the address you end up on": the full loopback URL the provider sent the browser to."""
    await _check_login(deps, actor, login_id)
    return await logins.finish_redirect(deps, actor.user_id, login_id, redirect_url)


async def login_cancel(deps: Deps, actor: scope.Actor, login_id: uuid.UUID) -> None:
    await _check_login(deps, actor, login_id)
    await logins.cancel(deps, actor.user_id, login_id)


async def update(
    deps: Deps,
    actor: scope.Actor,
    account_id: uuid.UUID,
    *,
    label: str | None = None,
    limit_pct: int | None = None,
    paused: bool | None = None,
) -> dict[str, Any]:
    """Partial: None keeps a field. `limit_pct` 10..100 in steps of 5 (400 otherwise); `paused` stops new requests
    at once (status `paused`, `kc_status` on the deployment, redis-kc) and resumes them."""
    if limit_pct is not None and not (
        LIMIT_MIN <= limit_pct <= LIMIT_MAX and limit_pct % LIMIT_STEP == 0 and type(limit_pct) is int
    ):
        raise KeyConnectError(400, Code.BAD_REQUEST, "Use a multiple of 5 between 10 and 100")
    async with deps.sessions() as session:
        await _group_account(session, actor, account_id)  # scope before any change
    if label is not None:
        await naming.rename(deps, actor, account_id, label)
    if limit_pct is not None or paused is not None:
        async with deps.sessions() as session, session.begin():
            a = await _group_account(session, actor, account_id, lock=True)
            if limit_pct is not None and limit_pct != a.limit_pct:
                before, a.limit_pct = a.limit_pct, limit_pct
                _audit(session, actor, a, "account.limit", {"limit_pct": before}, {"limit_pct": limit_pct})
            if paused is not None and paused != (a.status == "paused"):
                await _pause(deps, session, actor, a, paused)
            await session.flush()
            await store.mirror(deps.redis, a, await session.get(AccountCredential, a.id))
    async with deps.sessions() as session:
        return (await views.own(session, actor.user_id, [account_id]))[0]


async def _pause(deps: Deps, session: AsyncSession, actor: scope.Actor, a: Account, paused: bool) -> None:
    if not paused and a.admin_disabled:  # a realm admin's disable in LiteLLM wins (plugin re-enables it)
        raise KeyConnectError(409, Code.CONFLICT, "A realm admin paused this account.")
    before = a.status
    a.status, a.paused_by = ("paused", "keyconnect") if paused else ("active", None)
    _audit(session, actor, a, "account.pause" if paused else "account.resume", {"status": before}, {"status": a.status})
    await refresh.notify_status(session, a)
    if a.deployment_id:
        try:
            fields = {"kc_status": a.status, "kc_paused_by": a.paused_by}
            await deployments.update(
                session, deps.litellm, a.deployment_id, deployments.state_body(a.deployment_id, fields)
            )
        except (LiteLLMError, OSError) as e:  # routing follows redis-kc; the reconcile repairs the deployment
            log.warning("kc_status write failed for %s: %s", a.id, e)


def _audit(session: AsyncSession, actor: scope.Actor, a: Account, action: str, before: dict, after: dict) -> None:
    audit.record(
        session,
        actor=actor.user_id,
        action=action,
        source=actor.source,
        object_type="account",
        object_id=str(a.id),
        group_id=a.group_id,
        before=before,
        after=after,
    )


async def delete(deps: Deps, actor: scope.Actor, account_id: uuid.UUID) -> None:
    """Disconnect: unroutable at once, then the LiteLLM delete and the credentials (as a personal disconnect)."""
    async with deps.sessions() as session:
        await _group_account(session, actor, account_id)
    await disconnect_mod.disconnect(deps, actor, account_id)
