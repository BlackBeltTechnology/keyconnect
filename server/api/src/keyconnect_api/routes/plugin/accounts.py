"""Plugin Accounts and providers page APIs (admin-plugin "Accounts and providers page", "Pausing accounts and
providers"; tasks 6.2, 6.9, 6.15, 8.2).

- Accounts grouped by provider: owner (or "Shared with all groups"), group, status, limit, windows, last hour's error
  rate and slow requests per provider. No credential, provider email or provider account id.
- Pause / resume = litellm-admin "Admin disables an account": `admin_disabled`, status `paused`, `paused_by` admin,
  the deployment's `kc_status` written in the same transaction (a failed LiteLLM write changes nothing, else
  reconcile would read the live `active` as an admin re-enable), the owner notified, redis-kc rewritten.
- Gifts with "End gift" (`sharing.gifts.end`: both people notified).
- Providers shared with all groups (D18, D30): the picker's catalogue, a key (`shared.connect`) or a sign-in
  (`shared.start_login`, "Sign in again"), per-group caps; listed with the key's last 4 characters or who manages the
  sign-in and when it was renewed, and with each group's cap and what it used (USD of 7 days, or percent of a window).
- Group accounts (D24, task 9.10): listed with their group and `managed_by`; connecting one is the group admin's job in
  the web client. Realm admins pause, resume and disconnect them and shared providers here.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ... import audit
from ...accounts import deployments as acc_dep
from ...accounts import disconnect as disconnect_mod
from ...accounts import groupaccounts, logins, scope, shared, views
from ...accounts import service as accounts_service
from ...db.models import Account, AccountCredential, Gift, Group, RequestEventRow, User
from ...errors import Code, KeyConnectError, unavailable
from ...identity import service as identity_service
from ...identity import tenancy
from ...litellm_admin.client import LiteLLMError
from ...plugin import auth as pauth
from ...security import runtime
from ...sharing import gifts as sharing_gifts

router = APIRouter()
SOURCE = "LiteLLM plugin"
LISTED = ("disconnected", "removed")
SLOW_MS = 30_000
FAILED = ("provider_error", "overloaded", "provider_quota")


def _not_found(what: str) -> KeyConnectError:
    return KeyConnectError(404, Code.NOT_FOUND, f"{what} not found")


async def _names(session: AsyncSession, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = await session.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
    return dict(rows.all())


async def _group_names(session: AsyncSession) -> dict[str, str]:
    return dict((await session.execute(select(Group.id, Group.name))).all())


async def _hour_stats(session: AsyncSession, since: datetime) -> dict[str, dict[str, int]]:
    """Per provider: requests, failed (provider side) and slow (> 30 s) in the last hour."""
    q = (
        select(
            Account.provider_id,
            func.count(),
            func.count().filter(RequestEventRow.status_class.in_(FAILED)),
            func.count().filter(RequestEventRow.latency_ms > SLOW_MS),
        )
        .join(Account, Account.id == RequestEventRow.account_id)
        .where(RequestEventRow.ts >= since)
        .group_by(Account.provider_id)
    )
    return {p: {"requests": n, "failed": f, "slow": s} for p, n, f, s in (await session.execute(q)).all()}


async def _spent_7d(session: AsyncSession, since: datetime) -> dict[uuid.UUID, float]:
    q = (
        select(RequestEventRow.account_id, func.sum(RequestEventRow.cost_list_usd))
        .where(RequestEventRow.ts >= since, RequestEventRow.account_id.is_not(None))
        .group_by(RequestEventRow.account_id)
    )
    return {aid: float(v or 0) for aid, v in (await session.execute(q)).all() if aid is not None}


def _needs_attention(a: Account) -> bool:
    return a.status in ("needs_login", "refresh_failing", "paused") or a.admin_disabled


@router.get("/accounts")
async def list_accounts(who: pauth.Admin) -> dict[str, Any]:
    rt = runtime.get()
    now = datetime.fromtimestamp(await rt.now(), UTC)
    async with rt.db() as session:
        accounts = [a for a in await views._listed(session) if a.status not in LISTED]
        windows = await views._windows(session, [a.id for a in accounts], now.timestamp())
        pnames = await views.provider_names(session, {a.provider_id for a in accounts})
        people = await _names(session, {u for a in accounts for u in (a.owner_id, a.managed_by) if u})
        groups = await _group_names(session)
        stats = await _hour_stats(session, now - timedelta(hours=1))
        spent = await _spent_7d(session, now - timedelta(days=7))
        live = await shared.live_groups(session)
        by_group = await shared.group_spend(session, [a.id for a in accounts if a.shared_all], now - timedelta(days=7))
        logins_ = [a.id for a in accounts if a.shared_all and a.weekly_budget_usd is None]
        renewed = {i: await session.get(AccountCredential, i) for i in logins_}
    used = await shared.group_window_pct(identity_service.get().redis, logins_)
    rows: list[dict[str, Any]] = []
    providers: dict[str, dict[str, Any]] = {}
    for a in accounts:
        extra: dict[str, Any] = {}
        if a.shared_all:  # D18: the key's last 4 only; each group's cap and spend this week, by group name
            caps = shared.effective(a.shared_caps or {}, live)
            extra = {
                "key_end": a.key_end or "",
                "group_caps": {groups.get(g, g): v for g, v in caps.items()},
                "group_spent": {groups.get(g, g): round(v, 2) for g, v in by_group.get(a.id, {}).items()},
            }
            if a.id in used:  # a sign-in or plan key: capped by its limit windows, no dollars
                cred = renewed[a.id]
                at = cred.last_refresh_at if cred else None
                extra["group_used_pct"] = {groups.get(g, g): round(v, 1) for g, v in used[a.id].items()}
                extra["renewed_at"] = at.isoformat() if at else None
                extra["signed_out"] = a.status in groupaccounts.NEEDS_SIGN_IN
        rows.append(
            {
                **views._base(a, windows.get(a.id, []), pnames),
                "id": str(a.id),
                "tier": a.plan_name or "",
                "owner": {"user_id": a.owner_id, "name": people.get(a.owner_id, a.owner_id)} if a.owner_id else None,
                "group": {"id": a.group_id, "name": groups.get(a.group_id, "")} if a.group_id else None,
                "shared": a.shared_all,
                # a group account (D24) or a shared provider: no owner, the admin who connected it
                "managed_by": {"user_id": a.managed_by, "name": people.get(a.managed_by, a.managed_by)}
                if a.owner_id is None and a.managed_by
                else None,
                "admin_paused": a.admin_disabled,
                "needs_attention": _needs_attention(a),
                "weekly_budget_usd": a.weekly_budget_usd,
                "spent_7d_usd": round(spent.get(a.id, 0.0), 2),
                "models": sorted(a.models or []),
                **extra,
            }
        )
        p = providers.setdefault(
            a.provider_id, {"id": a.provider_id, "name": pnames.get(a.provider_id), "accounts": 0, "paused_n": 0}
        )
        p["accounts"] += 1
        p["paused_n"] += int(a.admin_disabled)
        p["attention"] = p.get("attention", 0) + int(_needs_attention(a))
    out = []
    for p in providers.values():
        s = stats.get(p["id"], {"requests": 0, "failed": 0, "slow": 0})
        out.append(
            {
                "id": p["id"],
                "name": p["name"],
                "accounts": p["accounts"],
                "attention": p["attention"],
                "paused": p["paused_n"] == p["accounts"],
                "requests_1h": s["requests"],
                "error_rate_1h": round(s["failed"] / s["requests"], 3) if s["requests"] else 0.0,
                "slow_1h": s["slow"],
            }
        )
    return {"accounts": rows, "providers": sorted(out, key=lambda p: p["name"] or p["id"])}


async def set_paused(session: AsyncSession, a: Account, paused: bool, actor: str, extra: dict | None = None) -> bool:
    """Admin pause / resume of one account in the caller's transaction; False when nothing changes."""
    if paused == a.admin_disabled:
        return False
    before = {"status": a.status, "admin_disabled": a.admin_disabled}
    if paused:
        a.admin_disabled, a.status, a.paused_by = True, "paused", "admin"
    else:
        a.admin_disabled, a.status, a.paused_by = False, "active", None
    if a.deployment_id:
        ll = identity_service.get().ll
        await acc_dep.update(session, ll, a.deployment_id, acc_dep.state_body(a.deployment_id, {"kc_status": a.status}))
    audit.record(
        session,
        actor=actor,
        action="account.admin_disable" if paused else "account.admin_enable",
        source=SOURCE,
        object_type="account",
        object_id=str(a.id),
        group_id=a.group_id,
        before=before,
        after={"status": a.status, "admin_disabled": a.admin_disabled, **(extra or {})},
    )
    if a.owner_id:
        payload = {"account_id": str(a.id), "status": a.status}
        if a.paused_by:
            payload["paused_by"] = a.paused_by
        from keyconnect_plugin.events import AppEventType

        await tenancy.notify(session, a.owner_id, AppEventType.ACCOUNT_CHANGED, payload)
    tenancy.touch(session, [a.id])
    return True


async def _commit_and_mirror(session: AsyncSession) -> None:
    await session.commit()
    await tenancy.remirror(session, identity_service.get().redis)


async def _pause_accounts(who: pauth.PluginAdmin, where: Any, paused: bool, extra: dict | None = None) -> int:
    rt = runtime.get()
    try:
        async with rt.db() as session:
            q = select(Account).where(where, Account.status.not_in(LISTED)).order_by(Account.id).with_for_update()
            n = 0
            for a in list((await session.execute(q)).scalars()):
                n += int(await set_paused(session, a, paused, who.user_id, extra))
            if extra and "provider" in extra:
                audit.record(
                    session,
                    actor=who.user_id,
                    action="provider.pause" if paused else "provider.resume",
                    source=SOURCE,
                    object_type="provider",
                    object_id=extra["provider"],
                    after={"accounts": n},
                )
            await _commit_and_mirror(session)
    except LiteLLMError:
        raise unavailable("LiteLLM did not take the change, nothing was paused. Try again.") from None
    return n


@router.post("/accounts/{account_id}/pause")
async def pause_account(account_id: uuid.UUID, who: pauth.Writer) -> dict:
    if not await _pause_accounts(who, Account.id == account_id, True) and not await _exists(account_id):
        raise _not_found("Account")
    return {"ok": True}


@router.post("/accounts/{account_id}/resume")
async def resume_account(account_id: uuid.UUID, who: pauth.Writer) -> dict:
    if not await _pause_accounts(who, Account.id == account_id, False) and not await _exists(account_id):
        raise _not_found("Account")
    return {"ok": True}


@router.delete("/accounts/{account_id}", status_code=204)
async def disconnect_account(account_id: uuid.UUID, who: pauth.Writer) -> None:
    """Disconnect a group account (D24) or a provider shared with all groups (D18, D30) as a realm admin. A person's
    account is 404, also the admin's own: its owner disconnects it in the desktop app."""
    async with runtime.get().db() as session:
        a = await session.get(Account, account_id)
        if a is None or a.owner_id is not None:
            raise _not_found("Account")
    await disconnect_mod.disconnect(accounts_service.get(), _actor(who), account_id)


async def _exists(account_id: uuid.UUID) -> bool:
    async with runtime.get().db() as session:
        return await session.get(Account, account_id) is not None


@router.post("/providers/{provider_id}/pause")
async def pause_provider(provider_id: str, who: pauth.Writer) -> dict:
    """Scenario "Provider outage": every account of the provider, one audit row for the provider."""
    n = await _pause_accounts(who, Account.provider_id == provider_id, True, {"provider": provider_id})
    return {"paused": n}


@router.post("/providers/{provider_id}/resume")
async def resume_provider(provider_id: str, who: pauth.Writer) -> dict:
    n = await _pause_accounts(who, Account.provider_id == provider_id, False, {"provider": provider_id})
    return {"resumed": n}


# ---------------------------------------------------------------- providers shared with all groups (D18)
Label = Annotated[str | None, Field(max_length=200)]


class SharedIn(BaseModel):
    provider: str = Field(max_length=100)
    api_key: str | None = Field(default=None, max_length=4096)
    fields: dict[str, str] = Field(default_factory=dict, max_length=20)  # the provider's other form fields
    weekly_budget_usd: Any = None
    group_cap_pct: Any = None  # None: an even split; else the cap of every group, percent of the weekly budget
    label: Label = None  # the account name; empty: "<Provider> (shared)"
    terms_confirmed: bool = False  # needed for a plan key


class SharedLoginIn(BaseModel):
    provider: str = Field(max_length=100)
    group_cap_pct: Any = None  # percent of every limit window
    label: Label = None
    terms_confirmed: bool = False


class RedirectIn(BaseModel):
    redirect_url: str = Field(max_length=8192)


class CapsIn(BaseModel):
    caps: dict[str, int | None]  # group id or "*" -> percent 0..100, None = back to the default


def _actor(who: pauth.PluginAdmin) -> scope.Actor:
    return scope.Actor(who.user_id, is_admin=True, source=SOURCE)


@router.post("/accounts/shared", status_code=201)
async def add_shared(body: SharedIn, who: pauth.Writer) -> dict:
    """Scenario "Company DeepSeek key for everyone": checked with one call, stored encrypted, never returned."""
    a = await shared.connect(
        accounts_service.get(),
        _actor(who),
        body.provider,
        {**body.fields, **({"api_key": body.api_key} if body.api_key is not None else {})},
        body.weekly_budget_usd,
        body.group_cap_pct,
        body.label,
        body.terms_confirmed,
    )
    return {"id": str(a.id)}


@router.get("/providers/catalogue")
async def catalogue(who: pauth.Admin) -> list[dict[str, Any]]:
    """ "Add shared provider": every provider the server can share."""
    async with accounts_service.get().sessions() as s:
        return await shared.catalogue(s)


def _login(st: logins.Started) -> dict[str, Any]:
    return {
        "login_id": str(st.login_id),
        "kind": "device" if st.kind == "device" else "paste",
        "authorize_url": st.authorize_url,
        "app_url": logins.app_url(st, runtime.get().settings.origin),
        "verification_uri": st.verification_uri,
        "user_code": st.user_code,
        "interval_s": st.interval_s,
        "expires_in_s": st.expires_in_s,
    }


def _login_status(st: logins.Status) -> dict[str, Any]:
    return {"status": st.status, "account_id": str(st.account_id) if st.account_id else None, "message": st.message}


@router.post("/accounts/shared/logins", status_code=201)
async def start_shared_login(body: SharedLoginIn, who: pauth.Writer) -> dict[str, Any]:
    st = await shared.start_login(
        accounts_service.get(),
        _actor(who),
        body.provider,
        terms_confirmed=body.terms_confirmed,
        group_cap_pct=body.group_cap_pct,
        label=body.label,
    )
    return _login(st)


@router.post("/accounts/{account_id}/relogin", status_code=201)
async def relogin_shared(account_id: uuid.UUID, who: pauth.Writer) -> dict[str, Any]:
    """ "Sign in again" on a shared sign-in, by any realm admin."""
    return _login(await shared.relogin(accounts_service.get(), _actor(who), account_id))


@router.get("/accounts/shared/logins/{login_id}")
async def shared_login_status(login_id: uuid.UUID, who: pauth.Admin) -> dict[str, Any]:
    return _login_status(await shared.login_status(accounts_service.get(), _actor(who), login_id))


@router.post("/accounts/shared/logins/{login_id}/redirect")
async def shared_login_redirect(login_id: uuid.UUID, body: RedirectIn, who: pauth.Writer) -> dict[str, Any]:
    st = await shared.login_redirect(accounts_service.get(), _actor(who), login_id, body.redirect_url)
    return _login_status(st)


@router.delete("/accounts/shared/logins/{login_id}", status_code=204)
async def cancel_shared_login(login_id: uuid.UUID, who: pauth.Writer) -> None:
    await shared.login_cancel(accounts_service.get(), _actor(who), login_id)


@router.put("/accounts/{account_id}/caps")
async def set_caps(account_id: uuid.UUID, body: CapsIn, who: pauth.Writer) -> dict:
    caps = await shared.set_caps(runtime.get().db, identity_service.get().redis, _actor(who), account_id, body.caps)
    return {"caps": caps}


# ---------------------------------------------------------------- gifts
@router.get("/gifts")
async def list_gifts(who: pauth.Admin) -> list[dict]:
    async with runtime.get().db() as session:
        q = select(Gift, Account).join(Account, Account.id == Gift.account_id).where(Gift.status != "ended")
        rows = (await session.execute(q.order_by(Gift.approved_at, Gift.id))).all()
        names = await _names(session, {g.giver_id for g, _ in rows} | {g.receiver_id for g, _ in rows})
        groups = await _group_names(session)
    return [
        {
            "id": str(g.id),
            "account": {"id": str(a.id), "label": a.label, "provider": a.provider_id},
            "giver": {"user_id": g.giver_id, "name": names.get(g.giver_id, g.giver_id)},
            "receiver": {"user_id": g.receiver_id, "name": names.get(g.receiver_id, g.receiver_id)},
            "group": {"id": g.group_id, "name": groups.get(g.group_id, "")},
            "amount": str(g.amount.normalize()),
            "unit": g.unit,
            "status": g.status,
            "approved_at": g.approved_at.isoformat() if g.approved_at else None,
            "ends_at": g.ends_at.isoformat() if g.ends_at else None,
        }
        for g, a in rows
    ]


@router.post("/gifts/{gift_id}/end")
async def end_gift(gift_id: uuid.UUID, who: pauth.Writer) -> dict:
    """Scenario "Gift given by mistake": ended at once, both people notified, audited."""
    rt = runtime.get()
    async with rt.db() as session:
        g = (await session.execute(select(Gift).where(Gift.id == gift_id).with_for_update())).scalar_one_or_none()
        if g is None:
            raise _not_found("Gift")
        now = datetime.fromtimestamp(await rt.now(), UTC)
        await sharing_gifts.end(session, g, "admin", now, actor=who.user_id, source=SOURCE)
        await session.commit()
    return {"ok": True}
