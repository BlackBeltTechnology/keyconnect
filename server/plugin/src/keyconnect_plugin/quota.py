"""Gate maths (quota spec), pure functions over a read-only view of one account. No I/O.

Units: percent plans (`subscription_window`, `subscription_requests`) count percent of each window; dollar
plans (`metered`, `prepaid`) count USD against `limit_pct` of the weekly budget over a rolling 7 days;
concurrency plans (`rate_limited`, `unlimited`) count request slots. A reservation (`Hold`) is in the
account's unit. Times are epoch ms.
"""

import math
import statistics
from collections.abc import Iterable
from dataclasses import dataclass, field

EPS = 1e-9
DEFAULT_RESERVATION_PCT = 0.5
DEFAULT_RESERVATION_BUDGET_SHARE = 0.005  # 0.5% of the weekly budget
FREE_HOLD_USD = 1e-6
ACTIVE_MS = 15 * 60 * 1000
STALE_CAP_S = 2 * 3600
WEEK_MS = 7 * 86400 * 1000
TAPER_SPAN_PCT = 20.0
PERCENT_PLANS = frozenset({"subscription_window", "subscription_requests"})
DOLLAR_PLANS = frozenset({"metered", "prepaid"})
CONCURRENCY_PLANS = frozenset({"rate_limited", "unlimited"})
REFRESH_FAILING_COUNT = 3
REFRESH_FAILING_MS = 15 * 60 * 1000


def unit_of(plan: str) -> str:
    if plan in DOLLAR_PLANS:
        return "usd"
    if plan in CONCURRENCY_PLANS:
        return "slot"
    return "pct"


@dataclass(frozen=True)
class Window:
    name: str
    used_pct: float
    reset_ms: int
    observed_ms: int
    length_s: int
    rate: float | None = None  # observed price-weighted tokens per percent
    owner_pace: float | None = None  # owner's maximum pace, percent per hour


@dataclass(frozen=True)
class Hold:
    """An in-flight reservation on the account."""

    user_id: str
    lane: str  # own | spare | gift:<id>
    amount: float


@dataclass(frozen=True)
class Gift:
    gift_id: str
    receiver: str
    amount: float  # percent of every window, or USD per rolling 7 days
    status: str = "active"
    ends_ms: int = 0  # 0 = until stopped
    approved_ms: int = 0
    used_pct: dict[str, float] = field(default_factory=dict)  # window -> percent used through the gift
    spend_7d: float = 0.0  # dollar gifts: receiver spend through it (read for dollar plans only)
    pace: dict[str, float] = field(default_factory=dict)  # window -> receiver's pace on the gift, percent/hour

    def live(self, now_ms: int) -> bool:
        return self.status == "active" and (self.ends_ms == 0 or now_ms < self.ends_ms)


@dataclass(frozen=True)
class Account:
    account_id: str
    owner: str
    group_id: str
    plan: str
    family: str = ""
    status: str = "active"
    deployment_id: str = ""
    models: frozenset[str] = frozenset()
    sharing: bool = False
    limit_pct: float | None = None
    leftovers: bool = False
    weekly_budget_usd: float = 0.0
    price: tuple[float, float] | None = None  # $ per input and output token its owner entered (own server), else None
    parallel_limit: int = 0
    token_expires_ms: int = 0  # 0 = no expiry (API key)
    refresh_failures: int = 0
    refresh_first_fail_ms: int = 0
    cooldown_until_ms: int = 0  # account cooldown, or the snapshot model's per-model refusal cooldown if later
    model_refusal: dict | None = None  # the snapshot model's active per-(account, model) refusal (provider error)
    windows: tuple[Window, ...] = ()
    holds: tuple[Hold, ...] = ()
    gifts: tuple[Gift, ...] = ()
    spend_7d: float = 0.0  # rolling 7-day USD spend (read for dollar plans only)
    active: dict[str, int] = field(default_factory=dict)  # spare-lane user -> last request ms
    inflight: dict[str, int] = field(default_factory=dict)  # user -> open requests
    pins: int = 0
    request_allowance: float = 0.0  # subscription_requests: monthly request allowance
    multipliers: dict[str, float] = field(default_factory=dict)  # provider definition: bare model id -> multiplier
    # Provider shared with all groups (owner and group ""): the caller's group's cap (0 = not listed), percent of the
    # weekly budget for a key (D18: with the group's 7-day spend and the time of its oldest entry in the week) or of
    # each limit window for a sign-in (D30: with the percent the group used in each window)
    shared_all: bool = False
    group_cap_pct: float = 0.0
    group_spend_7d: float = 0.0
    group_spend_oldest_ms: int = 0
    group_used_pct: dict[str, float] = field(default_factory=dict)  # window -> percent used by the caller's group

    def request_pct(self, model: str) -> tuple[float, bool] | None:
        """Request plans: (percent of the allowance one request on `model` counts, estimate); None otherwise."""
        if self.plan != "subscription_requests" or self.request_allowance <= 0:
            return None
        m, est = request_multiplier(model, self.multipliers)
        return request_plan_pct(m, self.request_allowance), est

    @property
    def unit(self) -> str:
        return unit_of(self.plan)


# ------------------------------------------------------------------ small formulas
def median(values: Iterable[float]) -> float | None:
    vals = list(values)
    return statistics.median(vals) if vals else None


def estimate_pct(history_weighted_tokens: list[float], rate: float | None) -> float:
    """Reservation in window percent: median of the caller's last 20 requests / observed rate, else 0.5%."""
    m = median(history_weighted_tokens[:20])
    if m is None or not rate:
        return DEFAULT_RESERVATION_PCT
    return m / rate


def estimate_priced(
    history_weighted_tokens: list[float], price: tuple[float, float], weekly_budget_usd: float
) -> float:
    """Reservation on an account with an entered price: the caller's usual tokens at that price, not what the model
    cost them elsewhere (an unknown price is counted at the catalog's highest). Free still holds a trace, so an
    account that gives others 0% stays closed to them."""
    m = median(history_weighted_tokens[:20])
    if not any(price):
        return FREE_HOLD_USD
    return m * (price[0] or price[1]) if m is not None else weekly_budget_usd * DEFAULT_RESERVATION_BUDGET_SHARE


def estimate_usd(history_list_usd: list[float], weekly_budget_usd: float) -> float:
    m = median(history_list_usd[:20])
    return m if m is not None else weekly_budget_usd * DEFAULT_RESERVATION_BUDGET_SHARE


def attribute_pct(weighted_tokens: float, rate: float | None) -> float:
    """Window percent attributed to one request (default 0.5% before any observed rate)."""
    if not rate:
        return DEFAULT_RESERVATION_PCT
    return max(0.0, weighted_tokens / rate)


def request_plan_pct(multiplier: float, allowance: float) -> float:
    return multiplier / allowance * 100.0


def request_multiplier(model: str, multipliers: dict[str, float]) -> tuple[float, bool]:
    """(multiplier, estimate): the definition's multiplier for the model (prefixed or bare id); a model it does not
    list counts at the definition's highest multiplier, marked as an estimate (1 when the definition lists none)."""
    for m in (model, model.split("/", 1)[-1]):
        if m in multipliers:
            return multipliers[m], False
    return max(multipliers.values(), default=1.0), True


def taper(limit_pct: float, used_pct: float) -> float:
    return min(1.0, max(0.0, (limit_pct - used_pct) / TAPER_SPAN_PCT))


def nearest_rank_p90(values: list[float]) -> float:
    s = sorted(values)
    return s[math.ceil(0.9 * len(s)) - 1]


def pace(completed_windows: list[list[float]], margin: float = 0.5) -> float | None:
    """Maximum pace from the complete bucket rates of the last 4 completed windows (oldest first)."""
    if len(completed_windows) < 2:
        return None
    rates = [r for w in completed_windows[-4:] for r in w]
    if not rates:
        return None
    return nearest_rank_p90(rates) * (1 + margin)


def gift_release(unused: float, pace_per_hour: float | None, hours_left: float, length_s: int) -> float:
    """Part of an unused gift released to the spare tokens: in the final 10% of the window, what the receiver
    will not need at their pace. No pace estimate releases nothing."""
    if pace_per_hour is None or not length_s or hours_left > 0.1 * length_s / 3600 + EPS:
        return 0.0
    return max(0.0, unused - pace_per_hour * hours_left)


def leftover_level(pace_per_hour: float | None, hours_left: float) -> float | None:
    if pace_per_hour is None:
        return None
    return 100.0 - pace_per_hour * hours_left


def leftovers(level: float | None, used_pct: float) -> float:
    return 0.0 if level is None else max(0.0, level - used_pct)


def concurrency_slots(parallel_limit: int, others_active: int, owner_inflight: int) -> int:
    """Slots per person other than the owner: one slot held for the owner, the rest split and floored."""
    if others_active <= 0:
        return 0
    free = parallel_limit - 1 - max(0, owner_inflight - 1)
    return max(0, free // others_active)


def rolling_spend(entries: Iterable[tuple[float, int]], now_ms: int) -> float:
    """Sum of (usd, ts_ms) entries in the rolling 7 days."""
    return sum(usd for usd, ts in entries if ts > now_ms - WEEK_MS)


def stale(w: Window, now_ms: int) -> bool:
    bound_s = min(2 * w.length_s, STALE_CAP_S) if w.length_s else STALE_CAP_S
    return now_ms - w.observed_ms > bound_s * 1000


# ------------------------------------------------------------------ account state
def refresh_failing(a: Account, now_ms: int) -> bool:
    if a.refresh_failures >= REFRESH_FAILING_COUNT and now_ms - a.refresh_first_fail_ms >= REFRESH_FAILING_MS:
        return True
    return a.refresh_failures >= 1 and token_expired(a, now_ms)


def token_expired(a: Account, now_ms: int) -> bool:
    return a.token_expires_ms > 0 and now_ms >= a.token_expires_ms


def unroutable_reason(a: Account, now_ms: int) -> str | None:
    """Why nobody may be routed to the account now (owner included), or None."""
    if a.status != "active":
        return a.status
    if refresh_failing(a, now_ms):
        return "refresh_failing"
    if token_expired(a, now_ms):
        return "token_expired"
    if a.cooldown_until_ms > now_ms:
        return "cooldown"
    return None


def usage_unknown(a: Account, now_ms: int) -> bool:
    """Percent plans need a fresh snapshot of every window to serve anyone but the owner."""
    if a.plan not in PERCENT_PLANS:
        return False
    return not a.windows or any(stale(w, now_ms) for w in a.windows)


def held(a: Account) -> float:
    return sum(h.amount for h in a.holds)


def held_by(a: Account, user_id: str, lane_prefix: str) -> float:
    return sum(h.amount for h in a.holds if h.user_id == user_id and h.lane.startswith(lane_prefix))


def gift_left(a: Account, g: Gift, window: str | None) -> float:
    """Unused part of a gift in a window (percent) or of its rolling 7 days (USD), after its in-flight holds."""
    inflight = sum(h.amount for h in a.holds if h.lane == f"gift:{g.gift_id}")
    used = g.spend_7d if window is None else g.used_pct.get(window, 0.0)
    return max(0.0, g.amount - used - inflight)


def unused_gifts(a: Account, now_ms: int, window: str | None) -> float:
    """Unused gifts still reserved against the spare tokens (after the release near the reset)."""
    w = next((x for x in a.windows if x.name == window), None)
    total = 0.0
    for g in a.gifts:
        if not g.live(now_ms):
            continue
        left = gift_left(a, g, window)
        if w is not None and a.plan in PERCENT_PLANS:
            left -= gift_release(left, g.pace.get(w.name), hours_left(w, now_ms), w.length_s)
        total += left
    return total


def hours_left(w: Window, now_ms: int) -> float:
    return max(0.0, (w.reset_ms - now_ms) / 3_600_000)


def last_room_ok(a: Account, resv: float) -> bool:
    """Non-owners need room (100% minus usage minus in-flight holds) of at least twice the reservation."""
    r = held(a)
    if a.plan in PERCENT_PLANS:
        return all(100.0 - w.used_pct - r + EPS >= 2 * resv for w in a.windows)
    if a.plan in DOLLAR_PLANS:
        return a.weekly_budget_usd - a.spend_7d - r + EPS >= 2 * resv
    return True


def spare_people(a: Account, caller: str, now_ms: int) -> int:
    active = {u for u, ts in a.active.items() if now_ms - ts < ACTIVE_MS and u != a.owner}
    return len(active | {caller})


def spare_allowance(a: Account, caller: str, now_ms: int) -> dict[str, float]:
    """Per window (key '' for dollar plans): the caller's allowance on the spare tokens (larger lane share)."""
    n = spare_people(a, caller, now_ms)
    out: dict[str, float] = {}
    if a.plan in DOLLAR_PLANS:
        cap = a.weekly_budget_usd * (a.limit_pct or 0) / 100
        out[""] = max(0.0, cap - a.spend_7d - unused_gifts(a, now_ms, None)) / n
        return out
    for w in a.windows:
        g = unused_gifts(a, now_ms, w.name)
        limit = a.limit_pct or 0.0
        share = max(0.0, limit - w.used_pct - g) / n * taper(limit, w.used_pct)
        if a.leftovers:
            level = leftover_level(w.owner_pace, hours_left(w, now_ms))
            share = max(share, leftovers(level, w.used_pct + g) / n)
        out[w.name] = share
    return out


def _spare_window_ok(a: Account, w: Window, mine: float, resv: float, now_ms: int, n: int) -> bool:
    r, g = held(a), unused_gifts(a, now_ms, w.name)
    limit = a.limit_pct or 0.0
    share = max(0.0, limit - w.used_pct - g) / n * taper(limit, w.used_pct)
    if w.used_pct + r + g + resv <= limit + EPS and mine + resv <= share + EPS:
        return True
    if a.leftovers:
        level = leftover_level(w.owner_pace, hours_left(w, now_ms))
        if level is not None:
            share_l = leftovers(level, w.used_pct + g) / n
            return w.used_pct + r + g + resv <= level + EPS and mine + resv <= share_l + EPS
    return False


# ------------------------------------------------------------------ gates (caller in the account's group)
def owner_may(a: Account, caller: str, now_ms: int) -> bool:
    """A group account (owner "", D24) is nobody's own: spare tokens only."""
    return bool(a.owner) and caller == a.owner and unroutable_reason(a, now_ms) is None


def gift_may(a: Account, g: Gift, caller: str, resv: float, now_ms: int) -> bool:
    """The whole reservation must fit the gift's unused part in every window (gift lanes are not tapered)."""
    if g.receiver != caller or not g.live(now_ms) or a.plan in CONCURRENCY_PLANS:
        return False
    if unroutable_reason(a, now_ms) or usage_unknown(a, now_ms) or not last_room_ok(a, resv):
        return False
    if a.plan in DOLLAR_PLANS:
        return gift_left(a, g, None) + EPS >= resv
    return all(gift_left(a, g, w.name) + EPS >= resv for w in a.windows)


def spare_may(a: Account, caller: str, resv: float, now_ms: int) -> bool:
    """Others on the group's spare tokens: limit/leftover lanes, fair split, the caller's allowance."""
    if caller == a.owner or not a.sharing or unroutable_reason(a, now_ms) or usage_unknown(a, now_ms):
        return False
    n = spare_people(a, caller, now_ms)
    if a.plan in CONCURRENCY_PLANS:
        slots = concurrency_slots(a.parallel_limit, n, a.inflight.get(a.owner, 0))
        return a.inflight.get(caller, 0) + 1 <= slots
    if not last_room_ok(a, resv):
        return False
    mine = held_by(a, caller, "spare")
    if a.plan in DOLLAR_PLANS:
        cap = a.weekly_budget_usd * (a.limit_pct or 0) / 100
        g = unused_gifts(a, now_ms, None)
        share = max(0.0, cap - a.spend_7d - g) / n
        return a.spend_7d + held(a) + g + resv <= cap + EPS and mine + resv <= share + EPS
    return all(_spare_window_ok(a, w, mine, resv, now_ms, n) for w in a.windows)


def shared_lane(group_id: str) -> str:
    return f"shared:{group_id}"


def shared_may(a: Account, group_id: str, resv: float, now_ms: int) -> bool:
    """A provider shared with all groups (D18), after own accounts and spare tokens: the group's 7-day spend on it
    plus its in-flight holds and the reservation stay within its cap (a share of the weekly budget), and the account
    keeps room for twice the reservation overall. A sign-in (D30, percent plans): the same in every limit window, the
    cap being percent points of the window; unknown usage closes it. Never a concurrency plan (nothing to cap)."""
    if not a.shared_all or a.group_cap_pct <= 0 or a.plan in CONCURRENCY_PLANS:
        return False
    if unroutable_reason(a, now_ms) or usage_unknown(a, now_ms) or not last_room_ok(a, resv):
        return False
    return shared_left(a, group_id) + EPS >= resv


def shared_left(a: Account, group_id: str) -> float:
    """What the group may still use under its cap after its in-flight holds: USD, or percent of the tightest window."""
    lane = shared_lane(group_id)
    inflight = sum(h.amount for h in a.holds if h.lane == lane)
    if a.plan in DOLLAR_PLANS:
        return a.weekly_budget_usd * a.group_cap_pct / 100 - a.group_spend_7d - inflight
    used = max((a.group_used_pct.get(w.name, 0.0) for w in a.windows), default=100.0)
    return a.group_cap_pct - used - inflight


def pinned_may(a: Account, caller: str, resv: float, now_ms: int) -> bool:
    """A pinned turn stays while the account has any room for the caller (taper/limit/allowance ignored)."""
    if unroutable_reason(a, now_ms):
        return False
    if caller == a.owner:
        return True
    if usage_unknown(a, now_ms):
        return False
    if not a.sharing and not any(g.receiver == caller and g.live(now_ms) for g in a.gifts):
        return False
    return last_room_ok(a, resv)


def spare_headroom(a: Account, now_ms: int) -> float:
    """Spare headroom after in-flight holds, in percent (ranking accounts inside the spare tokens)."""
    r = held(a)
    if a.plan in DOLLAR_PLANS:
        if not a.weekly_budget_usd:
            return 0.0
        cap = a.weekly_budget_usd * (a.limit_pct or 0) / 100
        return (cap - a.spend_7d - r - unused_gifts(a, now_ms, None)) / a.weekly_budget_usd * 100
    if a.plan in CONCURRENCY_PLANS:
        return float(a.parallel_limit - sum(a.inflight.values()))
    vals = window_headroom(a, now_ms)
    return min(v for _, v in vals) if vals else 0.0


def window_headroom(a: Account, now_ms: int) -> list[tuple[Window, float]]:
    """Each window's spare headroom after in-flight holds (percent plans); the minimum is the binding window."""
    r = held(a)
    out = []
    for w in a.windows:
        level = a.limit_pct or 0.0
        if a.leftovers:
            lv = leftover_level(w.owner_pace, hours_left(w, now_ms))
            level = max(level, lv if lv is not None else level)
        out.append((w, level - w.used_pct - r - unused_gifts(a, now_ms, w.name)))
    return out


def next_open_ms(a: Account, now_ms: int) -> int | None:
    """Earliest time the account may open again: its cooldown end, else its soonest window reset (a shared provider:
    when the group's oldest spend of the week drops out)."""
    if a.cooldown_until_ms > now_ms:
        return a.cooldown_until_ms
    resets = [w.reset_ms for w in a.windows if w.reset_ms > now_ms]
    if a.shared_all and a.group_spend_oldest_ms and a.group_spend_oldest_ms + WEEK_MS > now_ms:
        resets.append(a.group_spend_oldest_ms + WEEK_MS)
    return min(resets) if resets else None
