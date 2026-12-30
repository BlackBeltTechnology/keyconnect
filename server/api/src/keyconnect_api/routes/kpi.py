"""Per-user KPI API behind the six metrics tabs (usage-kpis). Browser class. WP-kpi.

Query: `scope` me|group|all (all and `group_id` admin only, else 403), `range` 1h|24h|7d|30d (else 400,
validated in the handler, not by FastAPI's 422). Buckets: 1h->1 min, 24h->15 min, 7d->1 h, 30d->1 day,
UTC-aligned, half-open, partial edges marked. Every tab also takes `models` and `people` (ids separated by commas; empty
= all): the rows of the scope that match both, so they never show more than the scope does. Data: `request_events`
and the ledger only.
"""

import dataclasses
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..auth import Principal, WebUser
from ..errors import ERROR_RESPONSES, Code, KeyConnectError, forbidden
from ..kpi import crosscheck, insight, queries
from ..kpi import service as kpi_service
from ..kpi.buckets import Window, window
from .common import AccountStatus, Person, Plan

router = APIRouter(prefix="/api/web/kpi", tags=["kpi"], responses=ERROR_RESPONSES)
SCOPES = ("me", "group", "all")
MAX_CHOSEN = 50


class Meta(BaseModel):
    scope: str
    range: str
    bucket_s: int
    start: str
    end: str
    no_group: bool = False  # admin without a group on me/group: empty data, "You have no group"


class Point(BaseModel):
    t: str  # bucket start, ISO 8601 UTC
    v: float | None
    partial: bool = False


class PctPoint(Point):
    p95: float | None = None  # v is p50


class Series(BaseModel):
    name: str  # model, provider or error class
    points: list[Point]


class Ranked(BaseModel):
    name: str
    value: float


class Overview(BaseModel):
    meta: Meta
    requests: int
    success_rate: float | None
    total_tokens: int
    cache_share: float | None  # cache_read / (input + cache_read)
    cost_usd: float
    cost_change_pct: float | None  # None when the previous period cost $0
    ttft_p50_ms: float | None
    ttft_p95_ms: float | None
    requests_over_time: list[Point]
    cost_over_time: list[Point]
    top_models: list[Ranked]
    top_people: list[Ranked] | None  # group and all scopes only


class ModelCost(BaseModel):
    model: str
    requests: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_usd: float
    estimate: bool


class CostCrossCheck(BaseModel):
    """Last daily check of the previous UTC day's list-price cost against LiteLLM's spend logs (admins)."""

    day: str
    checked_at: str
    status: str  # ok | mismatch | skipped
    reason: str | None
    keyconnect_usd: float
    litellm_usd: float | None
    diff_usd: float | None


class Cost(BaseModel):
    meta: Meta
    cost_usd: float
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_hit_rate: float | None  # share of requests with cache_read > 0
    tokens_by_model: list[Series]
    cost_by_provider: list[Ranked]
    models: list[ModelCost]
    cost_cross_check: CostCrossCheck | None = None  # admin, scope all only


class UsageSums(BaseModel):
    requests: int
    input: int
    output: int
    cache_read: int
    cost: float  # USD at list price


class UsagePoint(UsageSums):
    t: str


class ModelUsage(UsageSums):
    model: str
    estimate: bool


class HourRequests(BaseModel):
    t: str
    requests: int


class Usage(BaseModel):
    """Everything on the Usage page, for the chosen models only (`models` lists every model of the range)."""

    meta: Meta
    totals: UsageSums
    previous: UsageSums  # the same length of time before the range
    series: dict[str, list[UsagePoint]]  # model -> one point per bucket
    sources: dict[str, UsageSums]  # own|gift|spare always, shared|none when used
    hours: list[HourRequests] | None  # 7d and 30d
    models: list[ModelUsage]


class Filters(BaseModel):
    """Choices of the Models and People filters for a scope and range."""

    models: list[str]
    people: list[Person]  # empty for scope me


class Room(BaseModel):
    account_id: uuid.UUID
    label: str
    room: float  # the caller's room on that account, in its unit
    unit: str  # pct|usd|slot


class ModelPerf(BaseModel):
    model: str
    ttft_p50_ms: float | None
    ttft_p95_ms: float | None
    latency_p50_ms: float | None
    output_speed_p50_tps: float | None
    room: list[Room]


class Performance(BaseModel):
    meta: Meta
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    ttft_p50_ms: float | None
    ttft_p95_ms: float | None
    output_speed_p50_tps: float | None
    latency_over_time: list[PctPoint]  # v = p50, p95; null where no successful request
    ttft_over_time: list[PctPoint]
    by_model: dict[str, dict[str, list[Point]]]  # latency|ttft|speed -> the 5 most expensive models -> p50 per bucket
    models: list[ModelPerf]


class Reliability(BaseModel):
    meta: Meta
    success_rate: float | None
    errors: int
    failover_count: int | None  # None: gateway retry off, the tab hides it
    sticky_rate: float | None
    accounts_in_cooldown: int
    errors_over_time: list[Series]  # provider_quota, keyconnect_no_room, key_limit, overloaded, request_error
    sticky_over_time: list[Point]  # sticky hit rate (0-1) per bucket; null where no pinned turn


class WindowSplit(BaseModel):
    window: str
    used_pct: float | None
    reset_at: str | None
    owner_pct: float
    gifts_pct: float
    group_pct: float
    outside_pct: float  # "outside KeyConnect"


class AccountQuota(BaseModel):
    id: uuid.UUID
    label: str  # the account name (title)
    provider_name: str  # "Claude", shown under the name
    owner: Person | None  # None: a group account, or one shared with all groups (`shared_all`, scope all only)
    shared_all: bool = False
    plan: Plan
    status: AccountStatus
    windows: list[WindowSplit]
    spend_7d_usd: float | None  # dollar plans
    weekly_budget_usd: int | None
    value_this_month_usd: float
    fee_usd: float | None  # None: no "value vs fee" line


class Accounts(BaseModel):
    meta: Meta
    accounts: list[AccountQuota]


class PersonUsage(BaseModel):
    person: Person
    requests: int
    tokens: int
    cost_usd: float
    own_accounts: int
    used_from_others_pct: float | None  # 0 for a member without requests in the range
    signed_in: bool  # False: in the group in Keycloak, never signed in to KeyConnect
    last_sign_in: str | None  # newest web or desktop sign-in, ISO UTC


class People(BaseModel):
    meta: Meta
    people: list[PersonUsage]


class Insight(BaseModel):
    model: str
    intelligence_index: float | None
    median_speed_tps: float | None
    median_ttft_s: float | None
    price_input_per_mtok: float | None
    price_output_per_mtok: float | None


class ModelInsight(BaseModel):
    fetched_at: str | None
    attribution: str  # "Data from Artificial Analysis"
    attribution_url: str
    models: list[Insight]  # mapped models the caller can use only


class Chosen(BaseModel):
    models: tuple[str, ...]
    people: tuple[str, ...]


def _chosen(models: str | None = None, people: str | None = None) -> Chosen:
    def ids(text: str | None, what: str) -> tuple[str, ...]:
        out = tuple(x for x in dict.fromkeys((text or "").split(",")) if x)
        if len(out) > MAX_CHOSEN or any(len(x) > 255 for x in out):
            raise KeyConnectError(400, Code.BAD_REQUEST, f"Choose at most {MAX_CHOSEN} {what}")
        return out

    return Chosen(models=ids(models, "models"), people=ids(people, "people"))


Pick = Annotated[Chosen, Depends(_chosen)]


async def _ctx(
    who: Principal, scope: str, range_: str, group_id: str | None, pick: Chosen
) -> tuple[queries.Scope, Window]:
    sc, w = await _scope(who, scope, range_, group_id)
    return dataclasses.replace(sc, models=pick.models, people=pick.people), w


async def _scope(who: Principal, scope: str, range_: str, group_id: str | None) -> tuple[queries.Scope, Window]:
    """Validate in the handler (400/403 as specified, never 422); group and role come from `who` only."""
    if scope not in SCOPES:
        raise KeyConnectError(400, Code.BAD_REQUEST, "Unsupported scope, use one of me, group, all")
    try:
        w = window(range_, await kpi_service.request_now())
    except ValueError as e:
        raise KeyConnectError(400, Code.BAD_REQUEST, str(e)) from None
    if scope == "all":
        if not who.is_admin:
            raise forbidden()
        return queries.Scope("all", who.user_id, group_id), w
    if group_id and not who.is_admin and group_id != who.group_id:
        raise forbidden()
    if who.is_admin and who.group_state == "none":
        return queries.Scope(scope, who.user_id, empty=True), w
    own = who.require_group()
    if scope == "group":
        return queries.Scope("group", who.user_id, group_id if who.is_admin and group_id else own), w
    return queries.Scope("me", who.user_id), w


@router.get("/overview")
async def overview(
    who: WebUser, pick: Pick, scope: str = "me", range: str = "24h", group_id: str | None = None
) -> Overview:
    sc, w = await _ctx(who, scope, range, group_id, pick)
    async with kpi_service.read_session() as s:
        return Overview.model_validate(await queries.overview(s, sc, w))


@router.get("/cost")
async def cost(who: WebUser, pick: Pick, scope: str = "me", range: str = "24h", group_id: str | None = None) -> Cost:
    sc, w = await _ctx(who, scope, range, group_id, pick)
    async with kpi_service.read_session() as s:
        out = Cost.model_validate(await queries.cost(s, sc, w))
        if sc.kind == "all":
            check = await crosscheck.stored(s)
            out.cost_cross_check = CostCrossCheck.model_validate(check) if check else None
        return out


@router.get("/usage")
async def usage(who: WebUser, pick: Pick, scope: str = "me", range: str = "24h", group_id: str | None = None) -> Usage:
    sc, w = await _ctx(who, scope, range, group_id, pick)
    async with kpi_service.read_session() as s:
        return Usage.model_validate(await queries.usage(s, sc, w))


@router.get("/filters")
async def filters(who: WebUser, scope: str = "me", range: str = "24h", group_id: str | None = None) -> Filters:
    sc, w = await _scope(who, scope, range, group_id)
    async with kpi_service.read_session() as s:
        return Filters.model_validate(await queries.filters(s, sc, w))


@router.get("/performance")
async def performance(
    who: WebUser, pick: Pick, scope: str = "me", range: str = "24h", group_id: str | None = None
) -> Performance:
    sc, w = await _ctx(who, scope, range, group_id, pick)
    async with kpi_service.read_session() as s:
        rooms = None
        if who.group_state == "one" and who.group_id:
            rooms = await queries.rooms(s, kpi_service.redis(), who.user_id, who.group_id, w.end)
        return Performance.model_validate(await queries.performance(s, sc, w, rooms))


@router.get("/reliability")
async def reliability(
    who: WebUser, pick: Pick, scope: str = "me", range: str = "24h", group_id: str | None = None
) -> Reliability:
    sc, w = await _ctx(who, scope, range, group_id, pick)
    async with kpi_service.read_session() as s:
        return Reliability.model_validate(await queries.reliability(s, sc, w, kpi_service.redis()))


@router.get("/accounts")
async def accounts(
    who: WebUser, pick: Pick, scope: str = "me", range: str = "24h", group_id: str | None = None
) -> Accounts:
    sc, w = await _ctx(who, scope, range, group_id, pick)
    async with kpi_service.read_session() as s:
        return Accounts.model_validate(await queries.accounts(s, kpi_service.redis(), sc, w, w.end))


@router.get("/people")
async def people(
    who: WebUser, pick: Pick, scope: str = "group", range: str = "24h", group_id: str | None = None
) -> People:
    """Not available for scope me (400)."""
    if scope == "me":
        raise KeyConnectError(400, Code.BAD_REQUEST, "People KPIs need a group scope (group or all)")
    sc, w = await _ctx(who, scope, range, group_id, pick)
    async with kpi_service.read_session() as s:
        return People.model_validate(await queries.people(s, sc, w))


@router.get("/model-insight")
async def model_insight(who: WebUser) -> ModelInsight:
    """Cached Artificial Analysis copy (never fetched on a client call), mapped models the caller can use."""
    async with kpi_service.read_session() as s:
        usable = await queries.usable_models(s, who.group_id) if who.group_state == "one" and who.group_id else None
        if usable is None and not who.is_admin:
            usable = set()
        return ModelInsight.model_validate(await insight.view(s, usable))
