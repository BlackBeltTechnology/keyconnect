"""Event contracts between the plugin, keyconnect-api replicas and the desktop app (frozen in wave 0).

1. Redis streams in redis-kc (hooks -> keyconnect-api), each message a flat str->str map with `v`:
   - `REQUEST_STREAM`: one `RequestEvent` per model request, consumed into `request_events` (usage-kpis).
   - `SIGNAL_STREAM`: `Signal` messages: cooldown changes (persisted to Postgres) and refresh requests.
   Both are trimmed with `XADD ... MINID ~ <now-24h>`; consumer group `CONSUMER_GROUP`, consumer name = replica.
2. Pub/sub channels in redis-kc (`Channel`), payload JSON, fan-out to every replica.
3. Server-sent events on `/api/app/events` (`AppEventType`), stored in the `app_events` table 14 days.

A reader MUST ignore unknown fields and reject a message whose `v` is newer than it knows (log + ack).
"""

import dataclasses
import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Self

from .ledger import keys

VERSION = 1
REQUEST_STREAM = keys.request_stream()
SIGNAL_STREAM = keys.signal_stream()
CONSUMER_GROUP = "keyconnect-api"
STREAM_RETENTION_MS = 24 * 3600 * 1000


class Source(StrEnum):
    OWN = "own"
    GIFT = "gift"
    SPARE = "spare"
    SHARED = "shared"  # a provider shared with all groups (D18), after own accounts and spare tokens
    NONE = "none"  # refused before an account served it


class Origin(StrEnum):
    """Failure origin (spike 2.9): only `provider` may set a cooldown."""

    NONE = "none"
    PROVIDER = "provider"
    LITELLM = "litellm"
    GATEWAY = "gateway"


class StatusClass(StrEnum):
    """Reliability classes (usage-kpis)."""

    SUCCESS = "success"
    PROVIDER_QUOTA = "provider_quota"  # provider 429
    PROVIDER_ERROR = "provider_error"  # provider 5xx, timeout
    OVERLOADED = "overloaded"  # Claude 529 (seen as 500 "overloaded")
    KEYCONNECT_NO_ROOM = "keyconnect_no_room"
    GATEWAY_REFUSAL = "gateway_refusal"  # any other keyconnect_* refusal, incl. keyconnect_empty_output
    KEY_LIMIT = "key_limit"  # LiteLLM key rpm/parallel limit
    REQUEST_ERROR = "request_error"  # other 4xx


class Dialect(StrEnum):
    RESPONSES = "responses"
    CHAT = "chat"
    MESSAGES = "messages"


def _enc(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def _dec(tp: Any, raw: str) -> Any:
    base = tp.__args__[0] if getattr(tp, "__args__", None) else tp  # `X | None` -> X
    if base is bool:
        return raw == "1"
    return base(raw)  # int, float, str, StrEnum


class _Flat:
    """Flat str->str (de)serialisation for stream messages; None fields are omitted."""

    def to_fields(self) -> dict[str, str]:
        out = {"v": str(VERSION)}
        for f in dataclasses.fields(self):  # type: ignore[arg-type]
            value = getattr(self, f.name)
            if value is not None:
                out[f.name] = _enc(value)
        return out

    @classmethod
    def from_fields(cls, fields: dict[str, str]) -> Self:
        version = int(fields.get("v", "0"))
        if version > VERSION:
            raise ValueError(f"{cls.__name__} v{version} is newer than v{VERSION}")
        hints = {f.name: f.type for f in dataclasses.fields(cls)}  # type: ignore[arg-type]
        kwargs = {name: _dec(hints[name], raw) for name, raw in fields.items() if name in hints}
        return cls(**kwargs)


@dataclass(frozen=True)
class RequestEvent(_Flat):
    """One model request (usage-kpis "Every request is recorded"). Written once per litellm_call_id."""

    request_id: str  # litellm_call_id
    ts_ms: int  # request start
    user_id: str
    group_id: str  # group at request time
    model: str  # provider-prefixed id
    dialect: Dialect
    status_class: StatusClass
    origin: Origin = Origin.NONE
    http_status: int = 200
    error_type: str | None = None  # e.g. keyconnect_no_room, rate_limit_error
    key_hash: str | None = None  # LiteLLM hashed token, never the key
    account_id: str | None = None
    deployment_id: str | None = None
    provider_family: str | None = None
    source: Source = Source.NONE
    gift_id: str | None = None
    gift_giver_id: str | None = None
    streamed: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cost_list_usd: float = 0.0
    cost_actual_usd: float | None = None
    cost_estimate: bool = False  # sibling-price estimate (unknown model price)
    window_pct: float | None = None  # attributed window percent (quota attribution)
    window_estimate: bool = False  # window_pct is an estimate (request plan model without a multiplier)
    failover: bool = False
    sticky: bool = False  # a pinned turn that kept its account
    pinned: bool = False  # the turn carried a pin (kept or moved): sticky hit rate denominator (WP-kpi)
    ttft_ms: int | None = None
    latency_ms: int | None = None
    route_ms: float | None = None  # strategy + reservation time in the plugin (routing latency budget)


class SignalKind(StrEnum):
    COOLDOWN = "cooldown"  # cooldown set or cleared; api persists it to `cooldowns`
    REFRESH = "refresh"  # provider 401 or expired token seen; api refreshes in the background
    EMPTY_OUTPUT = "empty_output"  # output guard fired (counted, not a cooldown)
    WINDOW = "window"  # window snapshot from response headers applied in redis-kc; api persists it
    ACTUAL_COST = "actual_cost"  # provider's actual cost after settle replaced the list price; api updates the row


@dataclass(frozen=True)
class Signal(_Flat):
    kind: SignalKind
    account_id: str
    ts_ms: int
    reason: str | None = None  # 429|5xx|timeout|overload|401|expired
    until_ms: int | None = None  # cooldown end (0 = cleared)
    streak_429: int | None = None
    streak_5xx: int | None = None
    request_id: str | None = None
    window: str | None = None  # WINDOW: kc:win name (5h, 7d, ...)
    used_pct: float | None = None
    reset_ms: int | None = None
    length_s: int | None = None
    cost_actual_usd: float | None = None  # ACTUAL_COST: request_id's actual cost


class Channel(StrEnum):
    """Pub/sub channels in redis-kc. Payload: JSON object with the listed fields."""

    KEY_CACHE = "kc:chan:keycache"  # {key_hash} or {user_id}: drop cached /key/info (15 s cache) now
    MEMBERSHIP = "kc:chan:membership"  # {user_id, group_id, mirror_version}: membership or rules changed
    MAP_VERSION = "kc:chan:mapversion"  # {kc_map_version}: a new served model map is live
    APP_EVENTS = "kc:chan:appevents"  # {user_id, event_id}: new app_events row, wake that user's SSE streams
    SESSIONS = "kc:chan:sessions"  # {session_id?, user_id, reason}: close streams (revoke, group move, role)


def publish_payload(**fields: Any) -> str:
    return json.dumps(fields, separators=(",", ":"), sort_keys=True)


class AppEventType(StrEnum):
    """SSE `event:` names on /api/app/events. `data:` is JSON `AppEvent.payload`; `id:` is the app_events id."""

    ASK_RECEIVED = "ask.received"  # {ask_id, asker, account_id, amount, unit, duration, room_ok}
    ASK_ANSWERED = "ask.answered"  # {ask_id, answer yes|no, gift_id?, amount?, window_label?, queue_position?}
    ASK_CLOSED = "ask.closed"  # {ask_id, reason expired|account_disconnected|group_change}
    GIFT_STARTED = "gift.started"  # {gift_id, account_id, giver, receiver, amount, unit}
    GIFT_CHANGED = "gift.changed"  # {gift_id, amount, reason clamp}
    GIFT_ENDED = "gift.ended"  # {gift_id, reason stopped|expired|clamp|account_removed|group_change}
    GIFT_ALMOST_GONE = "gift.almost_gone"  # {gift_id, window, used_pct}
    QUEUE_LOW = "queue.low"  # {kind, left_pct, window, window_label, reset_ms}: running low, once per window
    QUEUE_OUT = "queue.out"  # same fields: nothing left before the spare tokens, once per window
    QUEUE_CHANGED = "queue.changed"  # {items}
    ACCOUNT_CHANGED = "account.changed"  # {account_id, status, paused_by?}
    KEY_REVOKED = "key.revoked"  # {key_ids, text}: an admin revoked the user's keys (admin-plugin)
    ACCOUNTS_PAUSED = "accounts.paused"  # {account_ids, reason, text}: one owner notification per batch
    LOGIN_REFRESH_FAILING = "login.refresh_failing"  # {account_id}
    LOGIN_EXPIRING = "login.expiring"  # {account_id, expires_ms}
    LOGIN_NEEDED = "login.needed"  # {account_id}
    LIMIT_CLAMPED = "sharing.clamped"  # {account_id, limit_pct}
    MEMBERSHIP_CHANGED = "membership.changed"  # {group_id?, group_state}
    SESSION_REVOKED = "session.revoked"  # {} then the stream closes
    RESYNC = "resync"  # {}: resume id older than kept events; reload all state


@dataclass(frozen=True)
class AppEvent:
    id: int
    type: AppEventType
    payload: dict[str, Any] = field(default_factory=dict)

    def to_sse(self) -> str:
        data = json.dumps(self.payload, separators=(",", ":"), sort_keys=True)
        return f"id: {self.id}\nevent: {self.type.value}\ndata: {data}\n\n"


SSE_HEARTBEAT = ": keepalive\n\n"
SSE_HEARTBEAT_S = 30
APP_EVENT_RETENTION_DAYS = 14
