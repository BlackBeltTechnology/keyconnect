"""Routing decision (gateway-runtime "One routing locus", share-requests queue), pure over a `Snapshot`.

Order: accounts of the caller's group that serve the model (LiteLLM candidate deployment + allow-list), plus
accounts of other groups behind a live gift the caller received (ask-only groups: only on that gift's lane, never
own/spare); 404 when none. A pinned conversation keeps its account while `quota.pinned_may`; otherwise the pin is
dropped and the move stays inside the pinned account's provider family. New conversations walk the queue
(own accounts, gifts, the group's spare tokens last): the first item that serves the model and has room.
Nothing with room: 429 `keyconnect_no_room` with Retry-After = the earliest reset. Degraded mode (redis-kc
unavailable) serves only the caller's own accounts.
"""

import dataclasses
import math
from dataclasses import dataclass, field

from keyconnect_plugin import quota as q
from keyconnect_plugin.events import Source

SPARE = "spare"
RACE_HOLDER = "\x00race"  # stands for holds other requests write between the read and the reserve
DEFAULT_RETRY_AFTER_S = 60


@dataclass(frozen=True)
class Snapshot:
    user_id: str
    group_id: str
    accounts: dict[str, q.Account]  # the caller's group's accounts + accounts behind the caller's foreign gifts
    queue: tuple[str, ...] = ()  # own:<id> | gift:<id> | spare
    pin_account: str | None = None
    history_weighted: tuple[float, ...] = ()  # caller's last 20 requests on the model
    history_usd: tuple[float, ...] = ()
    model: str = ""  # requested model (request plans count its multiplier)


@dataclass(frozen=True)
class Choice:
    account: q.Account
    lane: str  # own | spare | gift:<id>
    amount: float
    sticky: bool = False

    @property
    def unit(self) -> str:
        return self.account.unit

    @property
    def gift_id(self) -> str | None:
        return self.lane[5:] if self.lane.startswith("gift:") else None

    @property
    def source(self) -> Source:
        return Source.OWN if self.lane == "own" else Source.GIFT if self.gift_id else Source.SPARE


@dataclass(frozen=True)
class Refusal:
    status: int
    code: str
    message: str
    retry_after_s: int | None = None


@dataclass
class Decision:
    choice: Choice | None = None
    refusal: Refusal | None = None
    drop_pin: bool = False
    refresh: list[str] = field(default_factory=list)  # accounts skipped for an expired token


def estimate(a: q.Account, snap: Snapshot) -> float:
    if a.unit == "usd":
        return q.estimate_usd(list(snap.history_usd), a.weekly_budget_usd)
    if a.unit == "slot":
        return 1.0
    req = a.request_pct(snap.model)
    if req is not None:
        return req[0]
    rate = min(a.windows, key=lambda w: w.length_s).rate if a.windows else None
    return q.estimate_pct(list(snap.history_weighted), rate)


def _still_ok(c: Choice, caller: str, extra: float, now_ms: int) -> bool:
    a = c.account
    if extra:
        a = dataclasses.replace(a, holds=(*a.holds, q.Hold(RACE_HOLDER, c.lane, extra)))
    if c.sticky:
        return q.pinned_may(a, caller, c.amount, now_ms)
    if c.gift_id:
        g = next(g for g in a.gifts if g.gift_id == c.gift_id)
        return q.gift_may(a, g, caller, c.amount, now_ms)
    return q.spare_may(a, caller, c.amount, now_ms)


def hold_slack(c: Choice, caller: str, now_ms: int) -> float | None:
    """How much other people's holds on the account may grow between the decision's read and its reserve while
    the choice still passes its gate (7.52: the reserve re-checks it atomically). None = no hold-based gate."""
    a = c.account
    if c.lane == "own" or a.unit == "slot" or (c.sticky and caller == a.owner):
        return None
    lo, hi = 0.0, 100.0 if a.unit == "pct" else max(a.weekly_budget_usd, c.amount)
    if _still_ok(c, caller, hi, now_ms):
        return hi
    if not _still_ok(c, caller, lo, now_ms):
        return 0.0
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _still_ok(c, caller, mid, now_ms) else (lo, mid)
    return lo


def slot_cap(c: Choice, caller: str, now_ms: int) -> int | None:
    """The caller's share of a concurrency plan's spare slots, re-checked atomically by the reserve (7.55: several
    requests of one person, on several replicas, could each see the same in-flight count). None = no slot cap."""
    a = c.account
    if c.lane != SPARE or a.plan not in q.CONCURRENCY_PLANS:
        return None
    return q.concurrency_slots(a.parallel_limit, q.spare_people(a, caller, now_ms), a.inflight.get(a.owner, 0))


def default_queue(snap: Snapshot) -> tuple[str, ...]:
    own = sorted(a.account_id for a in snap.accounts.values() if a.owner == snap.user_id)
    gifts = sorted(
        (g.approved_ms, g.gift_id) for a in snap.accounts.values() for g in a.gifts if g.receiver == snap.user_id
    )
    return (*(f"own:{i}" for i in own), *(f"gift:{gid}" for _, gid in gifts), SPARE)


def _foreign_gift(a: q.Account, snap: Snapshot, now_ms: int) -> q.Gift | None:
    """Another group's account: the caller's live gift on it, the only way it may serve the caller."""
    return next((g for g in a.gifts if g.receiver == snap.user_id and g.live(now_ms)), None)


def _may_serve(a: q.Account, snap: Snapshot, now_ms: int) -> bool:
    return a.group_id == snap.group_id or _foreign_gift(a, snap, now_ms) is not None


def _lane_for_pinned(a: q.Account, snap: Snapshot, now_ms: int) -> str:
    if a.owner == snap.user_id:
        return "own"
    g = next((g for g in a.gifts if g.receiver == snap.user_id and g.live(now_ms)), None)
    return f"gift:{g.gift_id}" if g else SPARE


def _gift(snap: Snapshot, gift_id: str) -> tuple[q.Account, q.Gift] | None:
    for a in snap.accounts.values():
        for g in a.gifts:
            if g.gift_id == gift_id:
                return a, g
    return None


def _retry_after(accounts: list[q.Account], now_ms: int) -> int:
    opens = [t for a in accounts if (t := q.next_open_ms(a, now_ms)) is not None]
    if not opens:
        return DEFAULT_RETRY_AFTER_S
    return max(1, math.ceil((min(opens) - now_ms) / 1000))


def decide(
    snap: Snapshot,
    model: str,
    deployments: set[str],
    now_ms: int,
    degraded: bool = False,
    excluded: frozenset[str] = frozenset(),
) -> Decision:
    """`excluded`: deployments that already failed this request (gateway retry); they still count as serving."""
    d = Decision()
    serving = {
        a.account_id: a
        for a in snap.accounts.values()
        if _may_serve(a, snap, now_ms) and a.deployment_id in deployments and model in a.models
    }
    if degraded:
        serving = {i: a for i, a in serving.items() if a.owner == snap.user_id}
    if not serving and not degraded:
        d.refusal = Refusal(404, "keyconnect_model_not_available", f"No account in your group serves {model}")
        return d
    d.refresh = [i for i, a in serving.items() if q.unroutable_reason(a, now_ms) == "token_expired"]

    family = None
    pinned = serving.get(snap.pin_account or "")
    if pinned is not None:
        resv = estimate(pinned, snap)
        gift = _foreign_gift(pinned, snap, now_ms) if pinned.group_id != snap.group_id else None
        may = (
            q.gift_may(pinned, gift, snap.user_id, resv, now_ms)  # another group's account: only within the gift
            if gift is not None
            else q.pinned_may(pinned, snap.user_id, resv, now_ms)
        )
        if pinned.deployment_id not in excluded and may:
            # a foreign gift pin is not sticky: the reserve re-checks it as a gift (`_still_ok`)
            d.choice = Choice(pinned, _lane_for_pinned(pinned, snap, now_ms), resv, sticky=gift is None)
            return d
        family = pinned.family
    if snap.pin_account:
        d.drop_pin = True
    pool = {
        i: a for i, a in serving.items() if (family is None or a.family == family) and a.deployment_id not in excluded
    }

    queue = snap.queue or default_queue(snap)
    for item in queue if SPARE in queue else (*queue, SPARE):
        choice = _try_item(item, pool, snap, now_ms, degraded)
        if choice is not None:
            d.choice = choice
            return d
    closed = [a for a in serving.values() if family is None or a.family == family]
    d.refusal = Refusal(
        429, "keyconnect_no_room", "No account with room serves this model for you", _retry_after(closed, now_ms)
    )
    return d


def model_refused(
    snap: Snapshot, model: str, deployments: set[str], refused_now: frozenset[str], now_ms: int
) -> dict | None:
    """Every group account serving the model refused that model (in this request, deployments `refused_now`, or
    inside its per-(account, model) cooldown): the latest stored refusal (+ `deployment_id`), else None."""
    serving = [
        a
        for a in snap.accounts.values()
        if _may_serve(a, snap, now_ms) and a.deployment_id in deployments and model in a.models
    ]
    found: list[dict] = []
    for a in serving:
        r = a.model_refusal
        if r is not None:
            found.append({**r, "deployment_id": a.deployment_id})
        elif a.deployment_id not in refused_now:
            return None
    if not serving:
        return None
    if not found:  # refused only in this request (the hook answers with the exception it holds)
        return {"until_ms": now_ms, "status": 429, "type": "", "message": "", "deployment_id": ""}
    return max(found, key=lambda r: int(r.get("last_ms", 0)))


def _try_item(item: str, pool: dict[str, q.Account], snap: Snapshot, now_ms: int, degraded: bool) -> Choice | None:
    me = snap.user_id
    if item.startswith("own:"):
        a = pool.get(item[4:])
        if a is not None and q.owner_may(a, me, now_ms):
            return Choice(a, "own", estimate(a, snap))
        return None
    if degraded:
        return None
    if item.startswith("gift:"):
        found = _gift(snap, item[5:])
        if found is None or found[0].account_id not in pool:
            return None
        a, g = found
        resv = estimate(a, snap)
        return Choice(a, item, resv) if q.gift_may(a, g, me, resv, now_ms) else None
    if item == SPARE:
        best: tuple[float, int, str] | None = None
        pick = None
        for a in pool.values():
            if a.group_id != snap.group_id:
                continue
            resv = estimate(a, snap)
            if q.spare_may(a, me, resv, now_ms):
                rank = (-q.spare_headroom(a, now_ms), a.pins, a.account_id)
                if best is None or rank < best:
                    best, pick = rank, Choice(a, SPARE, resv)
        return pick
    return None
