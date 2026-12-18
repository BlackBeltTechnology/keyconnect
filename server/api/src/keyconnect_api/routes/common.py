"""Small shared request/response types for the route modules."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

Unit = Literal["pct", "usd"]  # percent of each window / of the monthly allowance, or USD per rolling 7 days
Plan = Literal["subscription_window", "subscription_requests", "metered", "prepaid", "rate_limited", "unlimited"]
AccountStatus = Literal["active", "needs_login", "refresh_failing", "paused", "admin_disabled", "removed"]
Duration = Literal["1d", "1w", "until_stopped"]


class StrictBody(BaseModel):
    """Base for request bodies: unknown fields are refused (no silent drops)."""

    model_config = ConfigDict(extra="forbid")


class Person(BaseModel):
    user_id: str
    name: str


class Group(BaseModel):
    id: str
    name: str


class Window(BaseModel):
    window: str  # 5h, 1d, 7d, 1mo
    used_pct: float | None  # None = usage unknown
    reset_at: str | None  # ISO 8601
    known: bool  # False: "Usage unknown, shared use paused"
    last_used_pct: float | None = None  # the stored value, also when stale (a signed-out row shows it dimmed)
    observed_at: str | None = None  # ISO 8601, when the snapshot was taken ("Last known 2 h ago")


class Accepted(BaseModel):
    ok: bool = True
