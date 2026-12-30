"""Desktop class: own accounts, providers, server-run provider logins, disconnect. WP-accounts.

Login flow (subscription-accounts, D15): `POST /api/app/logins` -> authorize URL + loopback port/path (or a
device code); the app opens the browser, catches the redirect on 127.0.0.1 and ::1 and posts the whole
URL to `/api/app/logins/{id}/redirect`; the server checks state, exchanges the code, stores the tokens.
The app never sees provider tokens.
"""

import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...accounts import allowlist, definitions, logins, naming, plans, scope, service, views
from ...accounts import disconnect as disconnect_mod
from ...auth import AppUser
from ...errors import Code, KeyConnectError
from ..common import AccountStatus, Person, Plan, StrictBody, Unit, Window

router = APIRouter()


class ConnectField(BaseModel):
    name: str
    label: str
    kind: Literal["secret", "text", "url", "json", "select"]
    required: bool
    hint: str | None
    options: list[str] | None


class Provider(BaseModel):
    id: str
    name: str
    family: str
    login: Literal["browser", "device", "api_key"]
    plan: Plan
    needs_weekly_budget: bool  # metered and prepaid plans
    device_code_fallback: bool  # browser login with a device flow: offered when the loopback port is busy
    generated: bool  # built from LiteLLM's provider list + models.dev
    straightforward: bool  # one API key and nothing else required; false = behind "More providers"
    needs_base_url: bool
    key_hint: str | None
    model_count: int  # live-catalog models of its prefix
    fields: list[ConnectField]  # the API-key form (api_key providers)
    # where the browser keeps the provider session a second login would reuse ("claude.ai"); None for keys
    sign_in_site: str | None


class GiftGiven(BaseModel):
    gift_id: uuid.UUID
    receiver: Person
    amount: Decimal
    unit: Unit
    window_label: str  # every 5 hours | every day | every week | every month
    ends_at: str | None


class OwnAccount(BaseModel):
    id: uuid.UUID
    label: str  # the account name ("Claude", "Claude 2", "Work"), shown everywhere the account appears
    provider: str
    provider_name: str  # "Claude"
    plan: Plan
    status: AccountStatus
    paused_by: Literal["keyconnect", "admin"] | None  # admin: "Paused by an admin"
    windows: list[Window]
    left_pct: float | None  # 100 - used of the most used window
    sharing_enabled: bool
    limit_pct: int | None
    leftovers_enabled: bool
    limit_min_pct: int | None  # max(10, gifts given rounded up to 5)
    limit_max_pct: int | None  # group highest, or the provider highest when lower
    weekly_budget_usd: int | None
    plan_name: str | None  # detected plan ("Max"); None: unknown
    fee_usd: Decimal | None  # the detected plan's price or the owner's "Plan fee"; None: unknown
    fee_by_owner: bool
    provider_email: str | None  # the owner's only; group members never see it
    managed_by: Person | None = None  # group account (D24): the admin who connected it; it has no owner
    gifts_given: list[GiftGiven]


class LoginStart(StrictBody):
    provider_id: str = Field(max_length=100)
    account_id: uuid.UUID | None = None  # sign in again
    weekly_budget_usd: int | None = Field(default=None, ge=1, le=100_000)
    fee_usd: Decimal | None = None  # ignored (older apps): the fee comes from the detected plan
    use_device_code: bool = False  # device-code fallback (provider `device_code_fallback`)
    label: str | None = Field(default=None, max_length=200)  # account name; default "Claude", "Claude 2", ...
    for_group: str | None = Field(default=None, max_length=64)  # a group account of this group (D24, admins only)


class DeviceCode(BaseModel):
    verification_uri: str
    user_code: str
    interval_s: int
    expires_in_s: int


class LoginStarted(BaseModel):
    login_id: uuid.UUID
    kind: Literal["browser", "device"]
    authorize_url: str | None  # https only
    loopback_port: int | None
    redirect_path: str | None
    device: DeviceCode | None


class PageLogin(LoginStarted):
    provider_name: str
    account_name: str  # the account signed in again, or the new one's name
    group_name: str | None  # None: shared with all groups
    sign_in_again: bool


class LoginStatus(BaseModel):
    login_id: uuid.UUID
    status: Literal["pending", "done", "expired", "denied", "failed", "cancelled"]
    account_id: uuid.UUID | None
    message: str | None  # e.g. "This account can't be connected here"
    authorize_url: str | None = None  # pending browser login: the same URL again ("Reopen browser")
    account_label: str | None = None  # done: "Connected as '<name>'" in the app and the browser page
    account_email: str | None = None  # done: the provider email (or login), the owner's own login only


class LoginRedirect(StrictBody):
    redirect_url: str = Field(max_length=8192)  # the full loopback URL the browser was sent to


class ApiKeyAccount(StrictBody):
    provider_id: str = Field(max_length=100)
    api_key: str | None = Field(default=None, max_length=4096)
    # the provider's other form fields by name (`fields` of /api/app/providers); secrets are sealed like the key
    fields: dict[str, str] = Field(default_factory=dict, max_length=20)
    weekly_budget_usd: int | None = Field(default=None, ge=1, le=100_000)
    fee_usd: Decimal | None = None  # ignored (older apps)
    label: str | None = Field(default=None, max_length=200)  # account name; default the provider name, numbered
    for_group: str | None = Field(default=None, max_length=64)  # a group account of this group (D24, admins only)


class AccountPatch(StrictBody):
    label: str | None = Field(default=None, max_length=200)  # trimmed, 1-40 characters, no control chars, unique
    # "Plan fee": USD per month, 0 to 100,000 with cents; null returns to the detected plan's price (or unknown)
    fee_usd: Decimal | None = None


def _started(s: logins.Started) -> LoginStarted:
    device = None
    if s.kind == "device":
        assert s.verification_uri and s.user_code and s.interval_s is not None and s.expires_in_s is not None
        device = DeviceCode(
            verification_uri=s.verification_uri,
            user_code=s.user_code,
            interval_s=s.interval_s,
            expires_in_s=s.expires_in_s,
        )
    return LoginStarted(
        login_id=s.login_id,
        kind="device" if s.kind == "device" else "browser",
        authorize_url=s.authorize_url,
        loopback_port=s.loopback_port,
        redirect_path=s.redirect_path,
        device=device,
    )


def _status(s: logins.Status) -> LoginStatus:
    return LoginStatus.model_validate(s, from_attributes=True)


@router.get("/api/app/providers")
async def providers(who: AppUser) -> list[Provider]:
    async with service.get().sessions() as s:
        defs = await definitions.offered(s)
    counts = allowlist.catalog_counts()
    return [
        Provider.model_validate(
            {
                **d.model_dump(),
                "straightforward": d.straightforward,
                "needs_base_url": d.needs_base_url,
                "needs_weekly_budget": d.needs_weekly_budget,
                "model_count": counts.get(d.deployment.model_prefix, 0),
                "fields": [f.model_dump() for f in d.form] if d.login == "api_key" else [],
                "sign_in_site": naming.sign_in_site(d),
            }
        )
        for d in defs
    ]


@router.get("/api/app/accounts")
async def accounts(who: AppUser) -> list[OwnAccount]:
    who.require_group()
    async with service.get().sessions() as s:
        return [OwnAccount.model_validate(a) for a in await views.own(s, who.user_id)]


@router.post("/api/app/accounts", status_code=201)
async def add_api_key_account(body: ApiKeyAccount, who: AppUser) -> OwnAccount:
    deps = service.get()
    values = {**body.fields, **({"api_key": body.api_key} if body.api_key is not None else {})}
    a = await logins.connect_api_key(
        deps,
        scope.Actor.of(who),
        who.require_group(),
        body.provider_id,
        values,
        body.weekly_budget_usd,
        body.fee_usd,
        label=body.label,
        for_group=body.for_group,
    )
    return await _own(deps, who.user_id, a.id)


async def _own(deps: service.Deps, user_id: str, account_id: uuid.UUID) -> OwnAccount:
    """The account as its owner (or, for a group account, its admins) sees it."""
    async with deps.sessions() as s:
        return OwnAccount.model_validate((await views.own(s, user_id, [account_id]))[0])


@router.patch("/api/app/accounts/{account_id}")
async def rename_account(account_id: uuid.UUID, body: AccountPatch, who: AppUser) -> OwnAccount:
    """Owner only: the account name (`label`, used wherever the account appears; 409 when the owner has it) and
    the plan fee (`fee_usd`; null: back to the detected plan's price). At least one of them."""
    who.require_group()
    deps = service.get()
    if not body.model_fields_set & {"label", "fee_usd"} or ("label" in body.model_fields_set and body.label is None):
        raise KeyConnectError(400, Code.BAD_REQUEST, "Send a name or a plan fee.")
    plans.check_fee(body.fee_usd)  # before the rename: a bad fee changes nothing
    actor = scope.Actor.of(who)
    if body.label is not None:
        await naming.rename(deps, actor, account_id, body.label)
    if "fee_usd" in body.model_fields_set:
        await plans.set_fee(deps, actor, account_id, body.fee_usd)
    return await _own(deps, who.user_id, account_id)


@router.delete("/api/app/accounts/{account_id}", status_code=204)
async def disconnect(account_id: uuid.UUID, who: AppUser) -> None:
    """Unroutable at once; gifts end, queues and open asks close; then LiteLLM delete, then credentials."""
    await disconnect_mod.disconnect(service.get(), scope.Actor.of(who), account_id)


@router.post("/api/app/logins", status_code=201)
async def start_login(body: LoginStart, who: AppUser) -> LoginStarted:
    """At most 3 pending logins per user; state bound to user and login, single use, 10 minutes."""
    deps = service.get()
    st = await logins.start(
        deps,
        scope.Actor.of(who),
        who.require_group(),
        body.provider_id,
        body.account_id,
        body.fee_usd,
        body.use_device_code,
        label=body.label,
        for_group=body.for_group,
    )
    if st.kind == "device":
        logins.spawn_device_poller(deps, st.login_id)
    return _started(st)


@router.get("/api/app/logins/{login_id}")
async def login_status(login_id: uuid.UUID, who: AppUser) -> LoginStatus:
    """A pending browser login carries its identical authorize URL again ("Reopen browser")."""
    return _status(await logins.status(service.get(), who.user_id, login_id))


@router.get("/api/app/logins/{login_id}/page")
async def page_login(login_id: uuid.UUID, who: AppUser) -> PageLogin:
    """A sign-in started in the web client or the plugin and opened here by `keyconnect://signin` (D32): what the app
    asks the person to confirm, and where it listens. 403: somebody else started it; 409: used, cancelled or expired."""
    p = await logins.page_login(service.get(), scope.Actor.of(who), login_id)
    return PageLogin(
        **_started(p.started).model_dump(),
        provider_name=p.provider_name,
        account_name=p.account_name,
        group_name=p.group_name,
        sign_in_again=p.sign_in_again,
    )


@router.post("/api/app/logins/{login_id}/redirect")
async def finish_login(login_id: uuid.UUID, body: LoginRedirect, who: AppUser) -> LoginStatus:
    return _status(await logins.finish_from_app(service.get(), scope.Actor.of(who), login_id, body.redirect_url))


@router.delete("/api/app/logins/{login_id}", status_code=204)
async def cancel_login(login_id: uuid.UUID, who: AppUser) -> None:
    await logins.cancel(service.get(), who.user_id, login_id)
