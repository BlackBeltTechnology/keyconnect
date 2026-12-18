"""Pure sharing rules (share-requests, quota): plan features, limit bounds, ask and gift amounts, room left
to give, message cleaning, window labels, bound clamps, queue order. No I/O; amounts are `Decimal` in the
account's unit (percent, or USD per rolling 7 days on dollar plans, where one step is 5% of the budget)."""

import math
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Any

from keyconnect_plugin.quota import CONCURRENCY_PLANS, DOLLAR_PLANS, PERCENT_PLANS

STEP_PCT = 5
MIN_LIMIT_PCT = 10
DEFAULT_ASK_PCT = 20
MAX_MESSAGE = 200
MAX_OPEN_ASKS = 5
NO_REPEAT_AFTER_NO_S = 24 * 3600
DURATION_S = {"1d": 86400, "1w": 7 * 86400, "until_stopped": None}
# `asks.duration` is varchar(8): "until_stopped" is stored as "until"
_DB_DURATION = {"until_stopped": "until"}
_API_DURATION = {v: k for k, v in _DB_DURATION.items()}


def duration_db(api_value: str) -> str:
    return _DB_DURATION.get(api_value, api_value)


def duration_api(db_value: str) -> str:
    return _API_DURATION.get(db_value, db_value)


WINDOW_LABEL = {"5h": "every 5 hours", "1d": "every day", "7d": "every week", "1mo": "every month"}
WINDOW_ORDER = list(WINDOW_LABEL)  # shortest first
CENT = Decimal("0.01")


class Invalid(ValueError):
    """A submitted value the rules do not allow (HTTP 400 or 409 by the caller)."""


def has_gifts(plan: str) -> bool:
    return plan in PERCENT_PLANS or plan in DOLLAR_PLANS


def unit(plan: str) -> str:
    return "usd" if plan in DOLLAR_PLANS else "pct"


def step(plan: str, weekly_budget_usd: int | None) -> Decimal:
    """One step in the account's unit: 5%, or 5% of the weekly budget in dollars."""
    if plan in DOLLAR_PLANS:
        return (Decimal(weekly_budget_usd or 0) * STEP_PCT / 100).quantize(CENT)
    return Decimal(STEP_PCT)


def pct_to_unit(pct: Decimal | int, plan: str, weekly_budget_usd: int | None) -> Decimal:
    if plan in DOLLAR_PLANS:
        return (Decimal(weekly_budget_usd or 0) * Decimal(pct) / 100).quantize(CENT)
    return Decimal(pct)


def unit_to_pct(amount: Decimal, plan: str, weekly_budget_usd: int | None) -> Decimal:
    if plan in DOLLAR_PLANS:
        return amount * 100 / Decimal(weekly_budget_usd) if weekly_budget_usd else Decimal(0)
    return amount


def floor_step(amount: Decimal, st: Decimal) -> Decimal:
    if st <= 0 or amount <= 0:
        return Decimal(0)
    return ((amount / st).to_integral_value(ROUND_FLOOR) * st).quantize(CENT)


def is_step(amount: Decimal, st: Decimal) -> bool:
    return st > 0 and amount > 0 and (amount / st) == (amount / st).to_integral_value()


# ------------------------------------------------------------------ settings
def check_features(plan: str, limit_pct: int | None, leftovers: bool) -> None:
    """quota "Sharing features per plan type": reject a setting the plan type does not have."""
    if plan in CONCURRENCY_PLANS and limit_pct is not None:
        raise Invalid("This plan has no limit")
    if leftovers and plan not in PERCENT_PLANS:
        raise Invalid("This plan cannot give away what you won't use")


def limit_bounds(rules: dict[str, Any], provider_bound: int | None, given_pct: Decimal) -> tuple[int, int]:
    """(lowest, highest) limit an owner may pick: max(10, gifts rounded up to 5) .. min(highest, provider)."""
    lo = max(MIN_LIMIT_PCT, STEP_PCT * math.ceil(given_pct / STEP_PCT))
    hi = int(rules["highestLimit"])
    if provider_bound is not None:
        hi = min(hi, provider_bound)
    return lo, hi


def check_limit(limit_pct: int, lo: int, hi: int) -> None:
    if limit_pct % STEP_PCT or not lo <= limit_pct <= hi:
        raise Invalid(f"Pick a limit from {lo}% to {hi}% in steps of 5%")


# ------------------------------------------------------------------ asks and gifts
def biggest(rules: dict[str, Any], plan: str, weekly_budget_usd: int | None) -> Decimal:
    return pct_to_unit(int(rules["biggestGift"]), plan, weekly_budget_usd)


def ask_default(rules: dict[str, Any], plan: str, weekly_budget_usd: int | None) -> Decimal:
    pct = min(DEFAULT_ASK_PCT, int(rules["biggestGift"]))
    return pct_to_unit(pct, plan, weekly_budget_usd)


def check_ask_amount(amount: Decimal, rules: dict[str, Any], plan: str, weekly_budget_usd: int | None) -> None:
    st = step(plan, weekly_budget_usd)
    if not is_step(amount, st) or amount > biggest(rules, plan, weekly_budget_usd):
        raise Invalid("Pick an amount from one step up to the group's biggest gift")


def room(
    rules: dict[str, Any], plan: str, weekly_budget_usd: int | None, limit_pct: int | None, given: Decimal
) -> Decimal:
    """Room left to give: min(biggest gift, owner's limit minus gifts given), in the account's unit."""
    limit = pct_to_unit(limit_pct or 0, plan, weekly_budget_usd)
    return max(Decimal(0), min(biggest(rules, plan, weekly_budget_usd), limit - given))


def room_pct(plan: str, weekly_budget_usd: int | None, limit_pct: int | None, given: Decimal) -> float:
    """Askable room for sorting: the owner's limit minus gifts given, as percent of the account, at least 0."""
    if plan in DOLLAR_PLANS:
        if not weekly_budget_usd:
            return 0.0
        given = given / Decimal(weekly_budget_usd) * 100
    return float(max(Decimal(0), Decimal(limit_pct or 0) - given))


def max_give(room_left: Decimal, plan: str, weekly_budget_usd: int | None) -> Decimal:
    return floor_step(room_left, step(plan, weekly_budget_usd))


def room_ok(room_left: Decimal, plan: str, weekly_budget_usd: int | None) -> bool:
    """At least one step (5%, or 5% of the budget) left to give."""
    st = step(plan, weekly_budget_usd)
    return st > 0 and room_left >= st


def ask_actions(asked: Decimal, room_left: Decimal, plan: str, weekly_budget_usd: int | None) -> list[dict[str, str]]:
    """Owner notification actions: "Yes, give N" (asked amount capped by the room, rounded down to the step),
    "Open", "Later"; with under one step of room no Yes action (the card says "Not enough room left to give")."""
    out = []
    if room_ok(room_left, plan, weekly_budget_usd):
        give = min(asked, max_give(room_left, plan, weekly_budget_usd))
        out.append({"id": "yes", "label": f"Yes, give {fmt_amount(give, unit(plan))}", "amount": str(give)})
    return [*out, {"id": "open", "label": "Open"}, {"id": "later", "label": "Later"}]


def clean_message(raw: str | None) -> str | None:
    """Plain text: line breaks become spaces, other control characters are dropped; > 200 chars refused."""
    if raw is None:
        return None
    text = raw.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    text = "".join(c for c in text if unicodedata.category(c) != "Cc")
    if len(text) > MAX_MESSAGE:
        raise Invalid(f"The message can have at most {MAX_MESSAGE} characters")
    return text or None


def window_label(windows: Sequence[str], plan: str) -> str:
    """Gifts are labelled by the account's longest window; dollar gifts are per rolling week."""
    if plan in DOLLAR_PLANS:
        return "every week"
    known = [w for w in windows if w in WINDOW_LABEL]
    if not known:
        return "every week"
    return WINDOW_LABEL[max(known, key=WINDOW_ORDER.index)]


def fmt_amount(amount: Decimal, unit_: str) -> str:
    if unit_ == "usd":
        a = amount.quantize(CENT)
        return f"${a:.0f}" if a == a.to_integral_value() else f"${a:.2f}"
    return f"{amount.normalize():f}%"


# ------------------------------------------------------------------ gift almost gone
ALMOST_GONE = 0.8


def almost_gone(amount: float, used: dict[str, tuple[float, int]], notified: dict[str, int]) -> tuple[str, int] | None:
    """(window, reset_ms) to notify once: the gift reached 80% used in the window closest to exhaustion
    (`used`: window -> (percent used through the gift, reset_ms)), not yet notified for that reset."""
    if not used or amount <= 0:
        return None
    w, (u, reset) = max(used.items(), key=lambda kv: kv[1][0])
    if u + 1e-9 >= ALMOST_GONE * amount and notified.get(w) != reset:
        return w, reset
    return None


# ------------------------------------------------------------------ bound clamps (quota)
@dataclass(frozen=True)
class GiftAmount:
    gift_id: Any
    amount: Decimal  # percent
    approved_order: int  # lower = approved earlier


@dataclass(frozen=True)
class Clamp:
    limit_pct: int | None  # new limit, or None when unchanged
    gifts: dict[Any, Decimal]  # gift id -> new amount (0 = ended), changed gifts only


def clamp(
    limit_pct: int | None, gifts: Sequence[GiftAmount], highest: int, provider_bound: int | None, biggest_pct: int
) -> Clamp:
    """Lowered bounds: gifts to the biggest gift, the limit to the highest (and provider) limit, then newest
    gifts shrink in 5% steps while gifts exceed the limit; a gift below 5% ends (amount 0)."""
    amounts = {g.gift_id: min(g.amount, Decimal(biggest_pct)) for g in gifts}
    hi = highest if provider_bound is None else min(highest, provider_bound)
    new_limit = limit_pct if limit_pct is None or limit_pct <= hi else hi
    if new_limit is not None:
        excess = sum(amounts.values(), Decimal(0)) - new_limit
        for g in sorted(gifts, key=lambda g: g.approved_order, reverse=True):
            if excess <= 0:
                break
            cut = min(amounts[g.gift_id], STEP_PCT * Decimal(math.ceil(excess / STEP_PCT)))
            amounts[g.gift_id] -= cut
            if amounts[g.gift_id] < STEP_PCT:
                cut += amounts[g.gift_id]
                amounts[g.gift_id] = Decimal(0)
            excess -= cut
    return Clamp(
        new_limit if new_limit != limit_pct else None,
        {g.gift_id: amounts[g.gift_id] for g in gifts if amounts[g.gift_id] != g.amount},
    )


# ------------------------------------------------------------------ queue
SPARE = "spare"


def normalize_queue(
    stored: Sequence[str], own: Sequence[str], gifts: Sequence[str], spare_movable: bool = False
) -> list[str]:
    """Stored order kept; gone items dropped; a new own account right after the last own item (first when
    there is none); new gifts (in approval order) just before `spare` when it is last, else at the end. `spare`
    keeps its stored place while the group lets members move it (`spareMovable`), else it goes last."""
    own_items = [f"own:{a}" for a in own]
    gift_items = [f"gift:{g}" for g in gifts]
    valid = set(own_items) | set(gift_items)
    if spare_movable:
        valid.add(SPARE)
    out = [i for i in dict.fromkeys(stored) if i in valid]
    for item in own_items:
        if item not in out:
            last_own = max((n for n, i in enumerate(out) if i.startswith("own:")), default=-1)
            out.insert(last_own + 1, item)
    if SPARE not in out:
        out.append(SPARE)
    for item in gift_items:
        if item not in out:
            out.insert(len(out) - 1 if out[-1] == SPARE else len(out), item)
    return out


def check_order(current: Sequence[str], submitted: Sequence[str], spare_movable: bool = False) -> None:
    """A reorder must be an exact permutation of the current queue, with `spare` last unless it is movable."""
    if len(submitted) != len(current) or sorted(submitted) != sorted(current) or len(set(submitted)) != len(submitted):
        raise Invalid("The order must hold exactly the items of your queue")
    if not spare_movable and submitted[-1] != SPARE:
        raise Invalid("The group's spare tokens stay last")


# ------------------------------------------------------------------------------------------- running low
LOW_PCT = 15  # share-requests "The queue reports running low"
WINDOW_NOUN = {"5h": "5-hour window", "1d": "day", "7d": "week", "1mo": "month"}  # "8% left this week"


@dataclass(frozen=True)
class Left:
    """What a queue item has left for the caller now: percent (None = usage unknown), tightest window, reset."""

    left_pct: float | None
    window: str | None
    reset_ms: int | None


def running_low(items: Sequence[Left]) -> dict[str, Any] | None:
    """The items before the spare tokens: `low` when the one with the most left has LOW_PCT or less, `out` when
    none has anything left, else None. Unknown usage counts as not low; no items is not low."""
    if not items or any(i.left_pct is None for i in items):
        return None
    best = max(items, key=lambda i: i.left_pct or 0.0)
    left = best.left_pct or 0.0
    if left > LOW_PCT:
        return None
    if left <= 0:
        best = min(items, key=lambda i: i.reset_ms or 0)  # out: the first item to open again
    return {
        "kind": "low" if left > 0 else "out",
        "left_pct": math.floor(left),
        "window": best.window,
        "window_label": WINDOW_NOUN.get(best.window or "", "week"),
        "reset_ms": best.reset_ms,
    }
