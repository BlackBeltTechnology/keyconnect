"""Provider definitions: versioned data (subscription-accounts "Provider definitions are versioned data").

The shipped files `providers/<id>.json` are the source; `sync_to_db` stores each new (id, version) in
`provider_definitions`, and `active(session, id)` returns the highest active version there. Logins and
refreshes always use the active version, so a changed endpoint needs only a server update (never an app
release). JSON keys are camelCase; every provider has a contract test (test-enforced).
"""

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ProviderDefinition

DIR = Path(__file__).parent / "providers"

# v1 closed list (cycle-3 F26); anything else is refused at start-login.
V1_SUBSCRIPTIONS = ("claude", "gemini", "kimi", "chatgpt", "copilot", "zai_glm")
V1_API_KEYS = ("openai_api", "anthropic_api", "deepseek", "openrouter", "mistral")

Plan = Literal["subscription_window", "subscription_requests", "metered", "prepaid", "rate_limited", "unlimited"]
DOLLAR_PLANS = ("metered", "prepaid")


class _M(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid", frozen=True)


class Loopback(_M):
    port: int = Field(ge=1024, le=65535)
    path: str = Field(pattern=r"^/")


class OAuth(_M):
    """Authorization code + S256 PKCE. `tokenFormat`: body encoding of the token endpoint."""

    authorize_url: str = Field(pattern=r"^https://")
    token_url: str = Field(pattern=r"^https://")
    client_id: str
    client_secret: str | None = None  # installed-app secrets (Google) are public by design
    scopes: str
    loopback: Loopback
    token_format: Literal["json", "form"] = "form"
    send_state: bool = False  # Anthropic wants `state` in the code exchange
    extra_authorize: dict[str, str] = {}


class Device(_M):
    """RFC 8628 device authorization grant."""

    device_code_url: str = Field(pattern=r"^https://")
    token_url: str = Field(pattern=r"^https://")
    client_id: str
    scope: str | None = None
    headers: dict[str, str] = {}


class Exchange(_M):
    """Copilot: the stored (GitHub) token is exchanged for the short-lived token the deployment holds."""

    url: str = Field(pattern=r"^https://")
    headers: dict[str, str] = {}


class Profile(_M):
    """Where a connected account's email is read later with its access token (backfill on refresh)."""

    url: str = Field(pattern=r"^https://")
    headers: dict[str, str] = {}
    email_paths: list[list[str]]


class Identity(_M):
    """Where the provider account id comes from: token response, a JWT in it, or a userinfo GET."""

    source: Literal["token", "access_jwt", "id_jwt", "userinfo"]
    path: list[str]
    email_path: list[str] | None = None  # same source: the provider email, shown to the owner only
    login_path: list[str] | None = None  # same source: the login shown instead when there is no email (GitHub)
    profile: Profile | None = None  # backfill source when the token answer lacks the email (userinfo: its url)
    url: str | None = Field(default=None, pattern=r"^https://")
    headers: dict[str, str] = {}


class Refresh(_M):
    min_interval_s: int | None = None  # provider minimum between refreshes (keep-alive base)
    refresh_token_lifetime_s: int | None = None  # idle lifetime of the refresh token, when known
    default_access_lifetime_s: int = 3600  # when the token response has no expires_in


class Deployment(_M):
    """One wildcard LiteLLM deployment per account (spike 2.5): `<modelPrefix>/*` -> `litellmModel`."""

    model_prefix: str
    litellm_model: str
    custom_llm_provider: str | None = None
    api_base: str | None = None
    api_base_from_exchange: list[str] | None = None  # Copilot: `endpoints.api` of the exchange answer
    # hosts that `api_base_from_exchange` may name (`.githubcopilot.com`: that domain and its subdomains); https
    api_base_hosts: list[str] = []
    extra_headers: dict[str, str] = {}
    # LiteLLM capability flags for every model of the deployment (`supports_reasoning`): an `openai/*` or
    # `anthropic/*` deployment of another vendor's models has no cost-map entry to answer them
    model_info: dict[str, bool] = {}


class UsageProject(_M):
    """Gemini: the account's Code Assist project, asked with the same token (POST `body`) before each reading. The
    usage endpoint is then a POST of `{project}`; an account without a project has no reading."""

    url: str = Field(pattern=r"^https://")
    body: dict[str, Any] = {}


class Quota(_M):
    headers: Literal["anthropic_unified", "codex", "none"] = "none"
    usage_url: str | None = Field(default=None, pattern=r"^https://")
    usage_headers: dict[str, str] = {}
    usage_auth: Literal["bearer", "key"] = "bearer"  # `Authorization: Bearer <credential>`, or the bare credential
    usage_project: UsageProject | None = None
    usage_format: Literal["anthropic", "wham", "copilot", "zai", "kimi", "gemini"] | None = None  # body of `usage_url`


class Models(_M):
    """The provider's model list (gateway-runtime "Per-account model allow-list"), asked with the account's token."""

    url: str = Field(pattern=r"^https://")
    headers: dict[str, str] = {}
    auth: Literal["bearer", "x-api-key"] = "bearer"
    format: Literal["data", "google"] = "data"  # `data[].id` (Anthropic, OpenAI-style) | `models[].name`


class PlanDetect(_M):
    """Where the login tells the plan: a claim of the access/id token, or the answer of one call with the access
    token (POST when `body` is set). `paths` are tried in order; the first value listed in `names` wins."""

    source: Literal["access_jwt", "id_jwt", "url"]
    paths: list[list[str]]
    url: str | None = Field(default=None, pattern=r"^https://")
    headers: dict[str, str] = {}
    body: dict[str, Any] | None = None


class Plans(_M):
    """Detected plan -> display name -> list price (USD per month, billed monthly, US). A plan with several prices
    (ChatGPT Pro tiers) has a name but no price: its fee stays unknown. Update with `pricesSource`/`pricesChecked`."""

    detect: PlanDetect
    names: dict[str, str]  # provider value -> plan name ("default_claude_max_20x" -> "Ultra")
    prices_usd: dict[str, float]  # plan name -> USD per month
    prices_source: str = Field(pattern=r"^https://")
    prices_checked: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


FieldKind = Literal["secret", "text", "url", "json", "select"]
SECRET_KINDS = ("secret", "json")  # sealed like an API key, never shown again


class ConnectField(_M):
    """One input of the API-key form; `name` is the LiteLLM credential param (`model` = SageMaker endpoint)."""

    name: str = Field(pattern=r"^[a-z0-9_]+$")
    label: str
    kind: FieldKind
    required: bool = False
    hint: str | None = None
    options: list[str] | None = None


# the price of a person's own server, whose models no catalog prices: LiteLLM's params take $ per token
INPUT_PRICE, OUTPUT_PRICE = "input_price_per_1m", "output_price_per_1m"
PRICE_PARAMS = {INPUT_PRICE: "input_cost_per_token", OUTPUT_PRICE: "output_cost_per_token"}
PRICE_FIELDS = [
    ConnectField(
        name=n, label=f"{side} price, $ per 1M tokens", kind="text", required=True, hint="0 if it costs nothing"
    )
    for n, side in ((INPUT_PRICE, "Input"), (OUTPUT_PRICE, "Output"))
]
API_KEY_FIELD = ConnectField(name="api_key", label="API key", kind="secret", required=True)


class Definition(_M):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    version: int = Field(ge=1)
    name: str
    family: str
    login: Literal["browser", "device", "api_key"]
    plan: Plan
    default_fee_usd: float | None = Field(default=None, ge=0)  # retired: stored versions before plan detection
    device_code_fallback: bool = False  # busy loopback port -> app offers device code
    api_key_prefix: str | None = None
    oauth: OAuth | None = None
    device: Device | None = None
    exchange: Exchange | None = None
    identity: Identity | None = None
    refresh: Refresh = Refresh()
    deployment: Deployment
    quota: Quota = Quota()
    plans: Plans | None = None  # plan + fee from the login; None: the fee stays unknown
    models: Models | None = None  # None: every served-catalog model with the deployment's prefix
    unverified: list[str] = []  # fields not yet checked against the real provider
    generated: bool = False  # built from LiteLLM's provider list + models.dev (accounts.generated)
    fields: list[ConnectField] = []  # api_key form; empty = one required API key
    key_hint: str | None = None
    fields_source: str | None = None  # where `fields` came from (build log, admin)
    models_from_base: bool = False  # OpenAI-style `<entered api_base>/models` lists the models (no catalog model)
    offered: bool = True  # False: a generated provider LiteLLM no longer lists (its accounts keep working)

    @property
    def needs_weekly_budget(self) -> bool:
        return self.plan in DOLLAR_PLANS

    @property
    def form(self) -> list[ConnectField]:
        return list(self.fields) or [API_KEY_FIELD]

    @property
    def needs_base_url(self) -> bool:
        return any(f.name == "api_base" and f.required for f in self.form)

    @property
    def straightforward(self) -> bool:
        """Exactly one required secret, the API key, and no other required field (shown without "More providers")."""
        req = [f for f in self.form if f.required]
        secrets = [f for f in self.form if f.kind in SECRET_KINDS]
        return [f.name for f in req] == ["api_key"] and [f.name for f in secrets] == ["api_key"]


def parse(raw: dict[str, Any]) -> Definition:
    d = Definition.model_validate(raw)
    if d.login == "browser" and d.oauth is None:
        raise ValueError(f"{d.id}: browser login needs `oauth`")
    if (d.login == "device" or d.device_code_fallback) and d.device is None:
        raise ValueError(f"{d.id}: device login or device-code fallback needs `device`")
    if d.login != "api_key" and d.identity is None:
        raise ValueError(f"{d.id}: provider logins need `identity`")
    return d


def shipped() -> dict[str, Definition]:
    """The definitions in this server build, by id."""
    out = {}
    for f in sorted(DIR.glob("*.json")):
        d = parse(json.loads(f.read_text()))
        if f.stem != d.id:
            raise ValueError(f"{f.name}: id {d.id} does not match the file name")
        out[d.id] = d
    return out


async def sync_to_db(session: AsyncSession) -> int:
    """Store shipped definitions whose (id, version) is new. Returns how many were added."""
    have = set((await session.execute(select(ProviderDefinition.id, ProviderDefinition.version))).tuples())
    added = 0
    for d in shipped().values():
        if (d.id, d.version) not in have:
            session.add(
                ProviderDefinition(id=d.id, version=d.version, family=d.family, definition=d.model_dump(by_alias=True))
            )
            added += 1
    await session.flush()
    return added


async def active(session: AsyncSession, provider_id: str) -> Definition | None:
    """Highest active version stored for `provider_id`, else the shipped one (fresh database)."""
    latest = (
        select(func.max(ProviderDefinition.version))
        .where(ProviderDefinition.id == provider_id, ProviderDefinition.active.is_(True))
        .scalar_subquery()
    )
    row = (
        await session.execute(
            select(ProviderDefinition).where(ProviderDefinition.id == provider_id, ProviderDefinition.version == latest)
        )
    ).scalar_one_or_none()
    d = parse(row.definition) if row is not None else shipped().get(provider_id)
    if d is not None:
        _quota_headers[provider_id] = d.quota.headers
    return d


_quota_headers: dict[str, str] = {}  # provider id -> `quota.headers` of the last active definition read


def quota_headers(provider_id: str) -> str:
    """Header kind for the redis-kc mirror (sync): the last active definition this process read, else the
    shipped one. A DB-only change reaches the mirror once any login/refresh/poll read it."""
    if provider_id not in _quota_headers:
        d = shipped().get(provider_id)
        _quota_headers[provider_id] = d.quota.headers if d else "none"
    return _quota_headers[provider_id]


def _content(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k != "version"}


async def sync_generated(session: AsyncSession, defs: dict[str, Definition]) -> int:
    """Store each generated definition whose content changed as the next version of its id (never over a
    hand-written id); one LiteLLM no longer lists gets a version with `offered: false`. Returns how many were stored."""
    rows = (await session.execute(select(ProviderDefinition).order_by(ProviderDefinition.version))).scalars()
    latest = {r.id: r for r in rows}
    hand = shipped()
    added = 0
    for d in defs.values():
        if d.id in hand:
            continue
        body = d.model_dump(by_alias=True, mode="json")
        prev = latest.get(d.id)
        if prev is not None and _content(prev.definition) == _content(body):
            continue
        version = prev.version + 1 if prev is not None else 1
        body["version"] = version
        session.add(ProviderDefinition(id=d.id, version=version, family=d.family, definition=body))
        added += 1
    for pid, row in latest.items():  # gone from LiteLLM's list: not offered any more, connected accounts unchanged
        body = dict(row.definition)
        if body.get("generated") and body.get("offered", True) and pid not in defs and pid not in hand:
            body.update(version=row.version + 1, offered=False)
            session.add(ProviderDefinition(id=pid, version=row.version + 1, family=row.family, definition=body))
            added += 1
    await session.flush()
    return added


async def offered(session: AsyncSession) -> list[Definition]:
    """Connect sheet: subscription logins in delivery order, then every API-key provider (hand-written and
    generated) by name."""
    rows = await session.execute(
        select(ProviderDefinition.id, ProviderDefinition.definition)
        .where(ProviderDefinition.active.is_(True))
        .order_by(ProviderDefinition.version)
    )
    stored = {i: body for i, body in rows.tuples()}  # highest active version wins
    by_id = {**shipped(), **{i: parse(b) for i, b in stored.items()}}
    defs = [d for d in by_id.values() if d.offered]
    order = {i: n for n, i in enumerate(V1_SUBSCRIPTIONS)}
    logins = sorted((d for d in defs if d.login != "api_key"), key=lambda d: order.get(d.id, len(order)))
    keys = sorted((d for d in defs if d.login == "api_key"), key=lambda d: (d.name.casefold(), d.id))
    return [*logins, *keys]
