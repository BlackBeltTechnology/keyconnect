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


class Identity(_M):
    """Where the provider account id comes from: token response, a JWT in it, or a userinfo GET."""

    source: Literal["token", "access_jwt", "id_jwt", "userinfo"]
    path: list[str]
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


class Quota(_M):
    headers: Literal["anthropic_unified", "codex", "none"] = "none"
    usage_url: str | None = Field(default=None, pattern=r"^https://")
    usage_headers: dict[str, str] = {}
    usage_format: Literal["anthropic", "wham", "copilot"] | None = None  # body shape of `usage_url`


class Models(_M):
    """The provider's model list (gateway-runtime "Per-account model allow-list"), asked with the account's token."""

    url: str = Field(pattern=r"^https://")
    headers: dict[str, str] = {}
    auth: Literal["bearer", "x-api-key"] = "bearer"
    format: Literal["data", "google"] = "data"  # `data[].id` (Anthropic, OpenAI-style) | `models[].name`


class Definition(_M):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    version: int = Field(ge=1)
    name: str
    family: str
    login: Literal["browser", "device", "api_key"]
    plan: Plan
    default_fee_usd: float | None = Field(default=None, ge=0)
    device_code_fallback: bool = False  # busy loopback port -> app offers device code
    api_key_prefix: str | None = None
    oauth: OAuth | None = None
    device: Device | None = None
    exchange: Exchange | None = None
    identity: Identity | None = None
    refresh: Refresh = Refresh()
    deployment: Deployment
    quota: Quota = Quota()
    models: Models | None = None  # None: every served-catalog model with the deployment's prefix
    unverified: list[str] = []  # fields not yet checked against the real provider

    @property
    def needs_weekly_budget(self) -> bool:
        return self.plan in DOLLAR_PLANS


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


def offered() -> list[Definition]:
    """Connect-sheet order: subscriptions in delivery order, then API-key vendors."""
    s = shipped()
    return [s[i] for i in (*V1_SUBSCRIPTIONS, *V1_API_KEYS) if i in s]
