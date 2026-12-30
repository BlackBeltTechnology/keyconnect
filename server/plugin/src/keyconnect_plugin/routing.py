"""Routing decision (gateway-runtime "One routing locus", share-requests queue), pure over a `Snapshot`.

Order: accounts of the caller's group that serve the model (LiteLLM candidate deployment + allow-list), plus
accounts of other groups behind a live gift the caller received (ask-only groups: only on that gift's lane, never
own/spare); 404 when none. A pinned conversation keeps its account while `quota.pinned_may`; otherwise the pin is
dropped and the move stays inside the pinned account's provider family. New conversations walk the queue
(own accounts, gifts, the group's spare tokens): the first item that serves the model and has room. A provider
shared with all groups (D18) comes after the whole queue, on lane `shared:<group>` within the group's cap.
Nothing with room: 429 `keyconnect_no_room` with Retry-After = the earliest reset. Degraded mode (redis-kc
unavailable) serves only the caller's own accounts.
"""

import dataclasses
import json
import math
from dataclasses import dataclass, field
from typing import Any

from keyconnect_plugin import quota as q
from keyconnect_plugin.events import Source

SPARE = "spare"
SHARED = "shared"  # trace item of the shared-provider step (lane `shared:<group>`)
RACE_HOLDER = "\x00race"  # stands for holds other requests write between the read and the reserve
DEFAULT_RETRY_AFTER_S = 60
# The realm default spare order (litellm-admin `keyconnect.sharing.spareOrder`, mirrored to `kc:group:*:rules`):
# the binding window's reset earliest first, then most spare headroom; pins and account id always break ties.
DEFAULT_SPARE_ORDER: tuple[dict[str, Any], ...] = ({"key": "reset", "dir": "asc"}, {"key": "headroom", "dir": "desc"})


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
    spare_order: tuple[dict[str, Any], ...] = DEFAULT_SPARE_ORDER  # the caller's group's spare order


@dataclass(frozen=True)
class Choice:
    account: q.Account
    lane: str  # own | spare | gift:<id> | shared:<group>
    amount: float
    sticky: bool = False

    @property
    def unit(self) -> str:
        return self.account.unit

    @property
    def gift_id(self) -> str | None:
        return self.lane[5:] if self.lane.startswith("gift:") else None

    @property
    def shared_group(self) -> str | None:
        return self.lane[7:] if self.lane.startswith("shared:") else None

    @property
    def source(self) -> Source:
        if self.shared_group is not None:
            return Source.SHARED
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
    if a.unit == "usd" and a.price is not None:
        return q.estimate_priced(list(snap.history_weighted), a.price, a.weekly_budget_usd)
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
    if c.shared_group is not None:
        return q.shared_may(a, c.shared_group, c.amount, now_ms)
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
    if a.shared_all:  # listed for the caller's group with a cap above 0 (never a wildcard)
        return a.group_cap_pct > 0
    return a.group_id == snap.group_id or _foreign_gift(a, snap, now_ms) is not None


def _lane_for_pinned(a: q.Account, snap: Snapshot, now_ms: int) -> str:
    if a.shared_all:
        return q.shared_lane(snap.group_id)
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
    trace: list[dict[str, Any]] | None = None,
) -> Decision:
    """`excluded`: deployments that already failed this request (gateway retry); they still count as serving.
    `trace`: when given, every queue item and candidate is appended with its verdict (`explain`)."""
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
        shared = pinned.shared_all
        gift = _foreign_gift(pinned, snap, now_ms) if pinned.group_id != snap.group_id and not shared else None
        if shared:  # a shared provider stays only within the group's cap (re-checked by the reserve, not sticky)
            may = q.shared_may(pinned, snap.group_id, resv, now_ms)
        elif gift is not None:  # another group's account: only within the gift
            may = q.gift_may(pinned, gift, snap.user_id, resv, now_ms)
        else:
            may = q.pinned_may(pinned, snap.user_id, resv, now_ms)
        if trace is not None:
            trace.append({"item": "pin", "account_id": pinned.account_id, "ok": bool(may), "reason": "pinned"})
        if pinned.deployment_id not in excluded and may:
            # a foreign gift pin is not sticky: the reserve re-checks it as a gift (`_still_ok`)
            sticky = gift is None and not shared
            d.choice = Choice(pinned, _lane_for_pinned(pinned, snap, now_ms), resv, sticky=sticky)
            return d
        family = pinned.family
    if snap.pin_account:
        d.drop_pin = True
    pool = {
        i: a for i, a in serving.items() if (family is None or a.family == family) and a.deployment_id not in excluded
    }

    queue = snap.queue or default_queue(snap)
    for item in queue if SPARE in queue else (*queue, SPARE):
        choice = _try_item(item, pool, snap, now_ms, degraded, trace)
        if choice is not None:
            d.choice = choice
            return d
    if not degraded:
        choice = _try_shared(pool, snap, now_ms, trace)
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


def _try_item(
    item: str,
    pool: dict[str, q.Account],
    snap: Snapshot,
    now_ms: int,
    degraded: bool,
    trace: list[dict[str, Any]] | None = None,
) -> Choice | None:
    me = snap.user_id

    def note(a: q.Account, ok: bool, reason: str, **extra: Any) -> None:
        if trace is not None:
            trace.append({"item": item, "account_id": a.account_id, "ok": ok, "reason": reason, **extra})

    if item.startswith("own:"):
        a = pool.get(item[4:])
        if a is not None:
            ok = q.owner_may(a, me, now_ms)
            note(a, ok, "owner" if ok else (q.unroutable_reason(a, now_ms) or "closed"))
            if ok:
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
        ok = q.gift_may(a, g, me, resv, now_ms)
        note(a, ok, "gift" if ok else "gift_used_or_closed")
        return Choice(a, item, resv) if ok else None
    if item == SPARE:
        best: tuple | None = None
        pick = None
        seen: list[dict[str, Any]] = []
        for a in pool.values():
            if a.group_id != snap.group_id:
                continue
            resv = estimate(a, snap)
            if q.spare_may(a, me, resv, now_ms):
                rank = spare_rank(a, snap.spare_order, now_ms)
                if trace is not None:
                    seen.append(
                        {
                            "item": item,
                            "account_id": a.account_id,
                            "ok": True,
                            "reason": "spare",
                            "values": spare_values(a, now_ms),
                            "_rank": rank,
                        }
                    )
                if best is None or rank < best:
                    best, pick = rank, Choice(a, SPARE, resv)
            elif trace is not None:
                seen.append(
                    {"item": item, "account_id": a.account_id, "ok": False, "reason": _spare_reason(a, me, now_ms)}
                )
        if trace is not None:
            seen.sort(key=lambda t: (not t["ok"], t.get("_rank", ())))
            for t in seen:
                t.pop("_rank", None)
                if t["ok"]:
                    t["picked"] = pick is not None and t["account_id"] == pick.account.account_id
                trace.append(t)
        return pick
    return None


def _try_shared(
    pool: dict[str, q.Account], snap: Snapshot, now_ms: int, trace: list[dict[str, Any]] | None
) -> Choice | None:
    """Providers shared with all groups, last (D18): a sign-in before a pay-per-token key (D30:
    its tokens expire anyway, the key costs money), then the one with the most room left under the group's cap."""
    best: tuple[bool, float, str] | None = None
    pick = None
    seen: list[dict[str, Any]] = []
    for a in pool.values():
        if not a.shared_all:
            continue
        resv = estimate(a, snap)
        ok = q.shared_may(a, snap.group_id, resv, now_ms)
        if ok:
            rank = (a.plan in q.DOLLAR_PLANS, -q.shared_left(a, snap.group_id), a.account_id)
            if best is None or rank < best:
                best, pick = rank, Choice(a, q.shared_lane(snap.group_id), resv)
        reason = "shared" if ok else (q.unroutable_reason(a, now_ms) or "group_cap")
        seen.append({"item": SHARED, "account_id": a.account_id, "ok": ok, "reason": reason})
    if trace is not None:
        for t in seen:
            if t["ok"]:
                t["picked"] = pick is not None and t["account_id"] == pick.account.account_id
            trace.append(t)
    return pick


def _spare_reason(a: q.Account, caller: str, now_ms: int) -> str:
    """Why `spare_may` refused, coarsely, for the explainer (same checks in the same order)."""
    if caller == a.owner:
        return "own_account"
    if not a.sharing:
        return "not_shared"
    if (why := q.unroutable_reason(a, now_ms)) is not None:
        return why
    if q.usage_unknown(a, now_ms):
        return "usage_unknown"
    return "no_room"


def explain(snap: Snapshot, model: str, deployments: set[str], now_ms: int) -> tuple[Decision, list[dict[str, Any]]]:
    """The decision `decide` makes now, plus its trace. Pure: no reservation, pin, active set or event."""
    trace: list[dict[str, Any]] = []
    return decide(snap, model, deployments, now_ms, trace=trace), trace


# ---- spare order (share-requests "Spare order sort keys")
def spare_order_of(raw_rules: str | None) -> tuple[dict[str, Any], ...]:
    """The spare order from a group's mirrored rules JSON; the realm default when absent or unreadable (the API
    validated it before mirroring, so a bad value here is a mirror fault, not a reason to refuse routing)."""
    try:
        order = json.loads(raw_rules or "{}").get("spareOrder")
    except (ValueError, AttributeError):
        return DEFAULT_SPARE_ORDER
    return tuple(order) if isinstance(order, list) and order else DEFAULT_SPARE_ORDER


def binding_reset_ms(a: q.Account, now_ms: int) -> float:
    """Reset time of the window with the least spare headroom; plans without a window reset never (inf)."""
    if a.plan in q.DOLLAR_PLANS or a.plan in q.CONCURRENCY_PLANS:
        return math.inf
    vals = q.window_headroom(a, now_ms)
    return float(min(vals, key=lambda wv: wv[1])[0].reset_ms) if vals else math.inf


def _capacity(a: q.Account) -> float | None:
    return min(a.windows, key=lambda w: w.length_s).rate if a.windows else None


def _key_value(a: q.Account, entry: dict[str, Any], now_ms: int) -> tuple[int, Any]:
    """(missing, comparable) so unknown values sort last whatever the direction."""
    key = str(entry.get("key"))
    if "rank" in entry:
        value = {"planType": a.plan, "provider": a.family, "owner": a.owner}.get(key, "")
        rank = entry["rank"]
        return (0, rank.index(value) if value in rank else len(rank))
    sign = -1 if entry.get("dir") == "desc" else 1
    if key == "reset":
        return (0, sign * binding_reset_ms(a, now_ms))
    if key == "headroom":
        return (0, sign * q.spare_headroom(a, now_ms))
    if key == "capacity":
        cap = _capacity(a)
        return (1, 0) if cap is None else (0, sign * cap)
    return (0, 0)


def spare_rank(a: q.Account, order: tuple[dict[str, Any], ...], now_ms: int) -> tuple:
    """Sort key inside the spare tokens: the group's order, then fewest pins, then account id. It only ranks
    accounts `spare_may` already allows; it never widens access."""
    return (*(_key_value(a, e, now_ms) for e in order), a.pins, a.account_id)


def spare_values(a: q.Account, now_ms: int) -> dict[str, Any]:
    """Every sort key's value for one account (explainer display); `reset` None = never."""
    reset = binding_reset_ms(a, now_ms)
    return {
        "reset": None if reset == math.inf else int(reset),
        "headroom": round(q.spare_headroom(a, now_ms), 2),
        "planType": a.plan,
        "provider": a.family,
        "capacity": _capacity(a),
        "owner": a.owner,
        "pins": a.pins,
    }
