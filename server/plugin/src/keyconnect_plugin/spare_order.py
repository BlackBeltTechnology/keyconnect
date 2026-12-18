"""Spare order in plain words and its preview (change group-admins-and-admin-plugin D9, D15), pure.

A stored `spareOrder` is "Try first" (an `owner` rank first: people whose shared accounts go first) plus a strategy:
"Expiring tokens first" (the realm default), "Most room left first" or a custom key list. `parts`/`join` split and
build it, `sentence` says it without sort-key ids (audit rows, the plugin's Groups page). `preview` reads one
`routing.explain` result for the editor: who answers, the people tried first who were skipped and why, the people
tried first who share nothing, and the next accounts if the first is full. Validation stays in
`keyconnect_api.identity.rules` (`validate_order`); ranking stays in `routing.spare_rank`, so the preview and the
next routing decision agree.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from keyconnect_plugin import routing

STRATEGIES: dict[str, tuple[dict[str, Any], ...]] = {
    "expiring": routing.DEFAULT_SPARE_ORDER,
    "room": ({"key": "headroom", "dir": "desc"}, {"key": "reset", "dir": "asc"}),
}
# other stored orders that read as a strategy: the rollback order of design D6 is "Most room left first"
ALIASES: dict[str, tuple[tuple[dict[str, Any], ...], ...]] = {"room": (({"key": "headroom", "dir": "desc"},),)}
STRATEGY_LABELS = {"expiring": "Expiring tokens first", "room": "Most room left first"}
KEY_LABELS = {
    "reset": "Resets first",
    "headroom": "Most room left",
    "planType": "Plan type",
    "provider": "Provider",
    "capacity": "Biggest plan",
    "owner": "Tried first",
}
NOT_SHARING = ("own_account", "not_shared")  # trace reasons that mean "not in the spare tokens at all"


@dataclass(frozen=True)
class Parts:
    pinned: tuple[str, ...]  # "Try first": user ids in the admin's order
    rest: tuple[dict[str, Any], ...]  # the sorting after them
    strategy: str  # expiring | room | custom


def parts(order: Sequence[dict[str, Any]] | None) -> Parts:
    """Split a stored spare order (None = realm default) into "Try first" and the strategy."""
    order = list(order or routing.DEFAULT_SPARE_ORDER)
    pinned: tuple[str, ...] = ()
    if order and order[0].get("key") == "owner":
        pinned, order = tuple(order[0].get("rank") or ()), order[1:]
    rest = tuple(order)
    strategy = next(
        (
            sid
            for sid, keys in STRATEGIES.items()
            if list(keys) == list(rest) or any(list(a) == list(rest) for a in ALIASES.get(sid, ()))
        ),
        "custom",
    )
    return Parts(pinned, rest, strategy)


def join(pinned: Sequence[str], rest: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The stored form: `owner` rank first when anybody is tried first, then the strategy's keys."""
    head = [{"key": "owner", "rank": list(pinned)}] if pinned else []
    return [*head, *(dict(e) for e in rest)]


def sentence(order: Sequence[dict[str, Any]] | None, names: Mapping[str, str] | None = None) -> str:
    """ "Ben, Johnny first, then expiring tokens first"; custom keys by their labels; never sort-key ids."""
    p = parts(order)
    how = (
        STRATEGY_LABELS[p.strategy]
        if p.strategy != "custom"
        else ", then ".join(KEY_LABELS[e["key"]].lower() for e in p.rest if e.get("key") in KEY_LABELS)
    )
    if not p.pinned:
        return how[:1].upper() + how[1:]
    first = ", ".join((names or {}).get(uid, uid).split(" ")[0] for uid in p.pinned)
    return f"{first} first, then {how[:1].lower() + how[1:]}"


def preview(
    decision: routing.Decision,
    trace: list[dict[str, Any]],
    order: Sequence[dict[str, Any]] | None,
    snap: routing.Snapshot,
) -> dict[str, Any]:
    """The editor's preview of `routing.explain(snap with the edited order, ...)`.

    `answer`: the picked account (`lane` own | spare | gift:<id>, `tried_first` when its owner is pinned) or None
    with `refusal` (the error code). `skipped`: spare accounts of people tried first that could not answer, with the
    routing reason (own accounts and unshared ones excluded). `shares_nothing`: people tried first (not the caller)
    with no shared account in the group. `then`: the other allowed spare accounts in rank order after the pick.
    """
    pinned = parts(order).pinned
    choice = decision.choice
    answer = None
    if choice is not None:
        owner = choice.account.owner
        answer = {
            "account_id": choice.account.account_id,
            "owner": owner,
            "lane": choice.lane,
            "tried_first": choice.lane == routing.SPARE and owner in pinned,
        }
    spare = [t for t in trace if t["item"] == routing.SPARE]
    owners = {a.account_id: a.owner for a in snap.accounts.values()}
    skipped = [
        {"owner": owners.get(t["account_id"], ""), "account_id": t["account_id"], "reason": t["reason"]}
        for t in spare
        if not t["ok"] and owners.get(t["account_id"]) in pinned and t["reason"] not in NOT_SHARING
    ]
    sharing = {a.owner for a in snap.accounts.values() if a.group_id == snap.group_id and a.sharing}
    picked = answer["account_id"] if answer else None
    return {
        "answer": answer,
        "refusal": decision.refusal.code if decision.refusal else None,
        "skipped": skipped,
        "shares_nothing": [uid for uid in pinned if uid != snap.user_id and uid not in sharing],
        "then": [t["account_id"] for t in spare if t["ok"] and t["account_id"] != picked],
    }
