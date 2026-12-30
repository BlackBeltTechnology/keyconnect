"""Browser class: "Group accounts" in My group (group-administration "Group account browser routes", task 9.10).

Scope first (`group.scope`: the caller's own group as its group admin, else 403 audited as refused), then an account
of another group answers 403 (refused row with that group) before any change; a personal or gone account answers 404
(`accounts.groupaccounts`). Writes count against `ga_write`. The service runs with an actor scoped to the home group
only (a realm admin manages other groups in the plugin), source "web (group admin)".

Sign-in from the browser (subscription-accounts "Group account login from the web client"): the provider's device code
where it has one (device providers and browser logins with a device-code fallback), else the authorize link and
"Paste the address you end up on". A new subscription login needs `terms_confirmed` (provider-terms warning).
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ...accounts import definitions, groupaccounts, logins, scope, service
from ...accounts.definitions import Definition
from ...auth import Principal, WebUser, web_csrf
from ...db.models import Account
from ...errors import Code, KeyConnectError, forbidden
from ...security import runtime
from ..common import AccountStatus, Person, Plan, StrictBody, Window
from .group import NOT_GROUP_ADMIN, SOURCE, _limit, _refused
from .group import scope as group_scope

router = APIRouter()
TERMS = "Confirm the provider-terms warning first."


class GroupAccount(BaseModel):
    id: uuid.UUID
    label: str
    provider: str
    provider_name: str
    plan: Plan
    plan_name: str | None
    status: AccountStatus
    paused_by: Literal["keyconnect", "admin"] | None
    limit_pct: int | None
    limit_min_pct: int | None
    limit_max_pct: int | None
    windows: list[Window]
    managed_by: Person | None


class ProviderField(BaseModel):
    name: str
    label: str
    kind: Literal["secret", "text", "url", "json", "select"]
    required: bool
    hint: str | None
    options: list[str] | None


class GroupProvider(BaseModel):
    id: str
    name: str
    subscription: bool  # a personal plan: the provider-terms warning before the login
    sign_in: Literal["api_key", "device", "paste"]
    needs_weekly_budget: bool
    fields: list[ProviderField]  # API-key form


class Connect(StrictBody):
    provider_id: str = Field(max_length=100)
    label: str | None = Field(default=None, max_length=200)
    api_key: str | None = Field(default=None, max_length=4096)
    fields: dict[str, str] = Field(default_factory=dict, max_length=20)
    weekly_budget_usd: int | None = Field(default=None, ge=1, le=100_000)
    group_id: str | None = None


class Patch(StrictBody):
    label: str | None = Field(default=None, max_length=200)
    limit_pct: int | None = None
    paused: bool | None = None
    group_id: str | None = None


class GroupLoginStart(StrictBody):
    provider_id: str = Field(max_length=100)
    label: str | None = Field(default=None, max_length=200)
    terms_confirmed: bool = False
    group_id: str | None = None


class GroupLogin(BaseModel):
    login_id: uuid.UUID
    kind: Literal["device", "paste"]
    authorize_url: str | None  # paste: open in a new tab
    app_url: str | None  # paste: the desktop app catches the redirect instead (D32)
    verification_uri: str | None  # device
    user_code: str | None
    interval_s: int | None
    expires_in_s: int | None


class GroupLoginStatus(BaseModel):
    login_id: uuid.UUID
    status: Literal["pending", "done", "expired", "denied", "failed", "cancelled"]
    account_id: uuid.UUID | None
    message: str | None
    account_label: str | None = None


class Redirect(StrictBody):
    redirect_url: str = Field(max_length=8192)


def _sign_in(d: Definition) -> Literal["api_key", "device", "paste"]:
    if d.login == "api_key":
        return "api_key"
    return "device" if d.login == "device" or d.device_code_fallback else "paste"


def _actor(who: Principal, gid: str) -> scope.Actor:
    """Home group only: never the realm-admin reach of `Actor.of` (that is the plugin's)."""
    return scope.Actor(who.user_id, False, gid, SOURCE)


async def _account_scope(who: Principal, action: str, gid: str, account_id: uuid.UUID) -> None:
    """Another group's group account: 403 and a refused row naming that group, before any change."""
    async with service.get().sessions() as s:
        a = await s.get(Account, account_id)
    if a is not None and a.owner_id is None and a.group_id != gid:
        await _refused(who, action, a.group_id, NOT_GROUP_ADMIN)
        raise forbidden(NOT_GROUP_ADMIN)


async def _definition(provider_id: str) -> Definition:
    async with service.get().sessions() as s:
        d = await definitions.active(s, provider_id)
    if d is None:
        raise KeyConnectError(404, Code.NOT_FOUND, "This provider can't be connected.")
    return d


def _https(url: str | None) -> str | None:
    """The page renders these as links: only https addresses (never `javascript:` or plain http) leave the server."""
    return url if url and url.lower().startswith("https://") else None


def _login(st: logins.Started) -> GroupLogin:
    return GroupLogin(
        login_id=st.login_id,
        kind="device" if st.kind == "device" else "paste",
        authorize_url=_https(st.authorize_url),
        app_url=logins.app_url(st, runtime.get().settings.origin),
        verification_uri=_https(st.verification_uri),
        user_code=st.user_code,
        interval_s=st.interval_s,
        expires_in_s=st.expires_in_s,
    )


def _status(st: logins.Status) -> GroupLoginStatus:
    return GroupLoginStatus.model_validate(st, from_attributes=True)


@router.get("/api/web/group/accounts")
async def list_accounts(who: WebUser, group_id: str | None = None) -> list[GroupAccount]:
    """Those needing a new sign-in first, then by name."""
    gid = await group_scope(who, "group.read", group_id)
    async with service.get().sessions() as s:
        rows = await groupaccounts.list_for_group(s, _actor(who, gid), gid)
    return [GroupAccount.model_validate(r) for r in rows]


@router.get("/api/web/group/providers")
async def providers(who: WebUser, group_id: str | None = None) -> list[GroupProvider]:
    """The Connect dialog: subscription logins, then API-key providers with one key and nothing else."""
    await group_scope(who, "group.read", group_id)
    async with service.get().sessions() as s:
        defs = await definitions.offered(s)
    return [
        GroupProvider(
            id=d.id,
            name=d.name,
            subscription=d.login != "api_key",
            sign_in=_sign_in(d),
            needs_weekly_budget=d.needs_weekly_budget,
            fields=[ProviderField.model_validate(f.model_dump()) for f in d.form] if d.login == "api_key" else [],
        )
        for d in defs
        if d.login != "api_key" or d.straightforward
    ]


@router.post("/api/web/group/accounts", status_code=201, dependencies=[Depends(web_csrf)])
async def connect(body: Connect, who: WebUser) -> GroupAccount:
    """An API key as a group account (limit 100%, "Managed by" the caller)."""
    gid = await group_scope(who, "group.account.connect", body.group_id)
    await _limit(who, "ga_write")
    values = {**body.fields, **({"api_key": body.api_key} if body.api_key is not None else {})}
    row = await groupaccounts.add_api_key(
        service.get(), _actor(who, gid), gid, body.provider_id, values, body.weekly_budget_usd, body.label
    )
    return GroupAccount.model_validate(row)


@router.patch("/api/web/group/accounts/{account_id}", dependencies=[Depends(web_csrf)])
async def update(account_id: uuid.UUID, body: Patch, who: WebUser) -> GroupAccount:
    """Name, limit (10..100 in steps of 5) and pause; each saves on its own."""
    gid = await group_scope(who, "group.account.update", body.group_id)
    await _account_scope(who, "group.account.update", gid, account_id)
    if body.label is None and body.limit_pct is None and body.paused is None:
        raise KeyConnectError(400, Code.BAD_REQUEST, "Send a name, a limit or pause.")
    await _limit(who, "ga_write")
    row = await groupaccounts.update(
        service.get(), _actor(who, gid), account_id, label=body.label, limit_pct=body.limit_pct, paused=body.paused
    )
    return GroupAccount.model_validate(row)


@router.delete("/api/web/group/accounts/{account_id}", status_code=204, dependencies=[Depends(web_csrf)])
async def disconnect(account_id: uuid.UUID, who: WebUser, group_id: str | None = None) -> None:
    gid = await group_scope(who, "group.account.disconnect", group_id)
    await _account_scope(who, "group.account.disconnect", gid, account_id)
    await _limit(who, "ga_write")
    await groupaccounts.delete(service.get(), _actor(who, gid), account_id)


@router.post("/api/web/group/accounts/{account_id}/relogin", status_code=201, dependencies=[Depends(web_csrf)])
async def relogin(account_id: uuid.UUID, who: WebUser, group_id: str | None = None) -> GroupLogin:
    """ "Sign in again" by any admin of the group; the first to finish clears it for all."""
    gid = await group_scope(who, "group.account.relogin", group_id)
    await _account_scope(who, "group.account.relogin", gid, account_id)
    await _limit(who, "ga_write")
    async with service.get().sessions() as s:
        a = await s.get(Account, account_id)
    d = await _definition(a.provider_id) if a is not None else None
    device = d is not None and _sign_in(d) == "device"
    return _login(await groupaccounts.relogin(service.get(), _actor(who, gid), account_id, use_device_code=device))


@router.post("/api/web/group/logins", status_code=201, dependencies=[Depends(web_csrf)])
async def start_login(body: GroupLoginStart, who: WebUser) -> GroupLogin:
    gid = await group_scope(who, "group.account.connect", body.group_id)
    d = await _definition(body.provider_id)
    if d.login == "api_key":
        raise KeyConnectError(400, Code.BAD_REQUEST, "This provider connects with an API key.")
    if not body.terms_confirmed:
        raise KeyConnectError(400, Code.BAD_REQUEST, TERMS)
    await _limit(who, "ga_write")
    st = await groupaccounts.start_login(
        service.get(),
        _actor(who, gid),
        gid,
        body.provider_id,
        use_device_code=_sign_in(d) == "device",
        label=body.label,
    )
    return _login(st)


@router.get("/api/web/group/logins/{login_id}")
async def login_status(login_id: uuid.UUID, who: WebUser, group_id: str | None = None) -> GroupLoginStatus:
    gid = await group_scope(who, "group.read", group_id)
    return _status(await groupaccounts.login_status(service.get(), _actor(who, gid), login_id))


@router.post("/api/web/group/logins/{login_id}/redirect", dependencies=[Depends(web_csrf)])
async def login_redirect(login_id: uuid.UUID, body: Redirect, who: WebUser) -> GroupLoginStatus:
    """ "Paste the address you end up on": the full address the provider sent the browser to."""
    gid = await group_scope(who, "group.account.connect")
    return _status(await groupaccounts.login_redirect(service.get(), _actor(who, gid), login_id, body.redirect_url))


@router.delete("/api/web/group/logins/{login_id}", status_code=204, dependencies=[Depends(web_csrf)])
async def cancel_login(login_id: uuid.UUID, who: WebUser) -> None:
    """Cancel in the dialog: nothing connects later, also when the desktop app or a provider page is still open."""
    gid = await group_scope(who, "group.account.connect")
    await groupaccounts.login_cancel(service.get(), _actor(who, gid), login_id)
