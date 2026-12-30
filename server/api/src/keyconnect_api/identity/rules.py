"""Sharing rules: Keycloak group attribute `keyconnect.sharing` validated over realm defaults (litellm-admin).

Percents are integers in steps of 5: 10 <= highestLimit <= 100, defaultLimit <= highestLimit,
5 <= biggestGift <= highestLimit, providerHighestLimit values 10..highestLimit; askExpiryDays 1..30;
leftoverMargin 0..50; spareMovable a bool; sortKeys a non-empty subset of SORT_KEYS; spareOrder 1..6 distinct keys
from sortKeys, each with a direction (`reset`, `headroom`, `capacity`) or a rank list (`planType`, `provider`,
`owner`). Missing fields take the realm defaults. Any invalid value rejects the whole value:
the last valid rules (or the defaults when none exist) stay in force and `error` says why (the caller
logs it and raises an operator alert).
"""

import json
from dataclasses import dataclass
from typing import Any

ATTRIBUTE = "keyconnect.sharing"
DIR_KEYS = ("reset", "headroom", "capacity")  # compared by value, `dir` asc | desc
RANK_KEYS = ("planType", "provider", "owner")  # compared by position in `rank`, unlisted last
SORT_KEYS = ("reset", "headroom", "planType", "provider", "capacity", "owner")
PLAN_TYPES = ("subscription_window", "subscription_requests", "metered", "prepaid", "rate_limited", "unlimited")
DEFAULTS: dict[str, Any] = {
    "highestLimit": 80,
    "defaultLimit": 50,
    "biggestGift": 50,
    "leftoverMargin": 10,
    "askExpiryDays": 7,
    "providerHighestLimit": {},
    "sortKeys": list(SORT_KEYS),
    "spareOrder": [{"key": "reset", "dir": "asc"}, {"key": "headroom", "dir": "desc"}],
    "spareMovable": True,  # members may move the group's spare tokens in their queue (share-requests)
}


def effective(row: Any) -> dict[str, Any]:
    """A group's stored rules (a GroupSharingRules row or None) over the realm defaults: an invalid row counts as none,
    and fields added after the row was saved (sortKeys, spareMovable on an upgraded install) take their defaults."""
    return {**DEFAULTS, **(dict(row.rules) if row is not None and row.valid else {})}


@dataclass(frozen=True)
class Parsed:
    rules: dict[str, Any]
    error: str | None = None


def _int(v: Any) -> bool:
    return type(v) is int


def _pct(v: Any, lo: int, hi: int) -> bool:
    return _int(v) and lo <= v <= hi and v % 5 == 0


def validate(r: dict[str, Any]) -> str | None:
    if set(r) - set(DEFAULTS):
        return f"unknown fields {sorted(set(r) - set(DEFAULTS))}"
    hi = r["highestLimit"]
    if not _pct(hi, 10, 100):
        return "highestLimit must be 10..100 in steps of 5"
    if not _pct(r["defaultLimit"], 10, hi):
        return "defaultLimit must be 10..highestLimit in steps of 5"
    if not _pct(r["biggestGift"], 5, hi):
        return "biggestGift must be 5..highestLimit in steps of 5"
    if not _pct(r["leftoverMargin"], 0, 50):
        return "leftoverMargin must be 0..50 in steps of 5"
    if not (_int(r["askExpiryDays"]) and 1 <= r["askExpiryDays"] <= 30):
        return "askExpiryDays must be an integer 1..30"
    phl = r["providerHighestLimit"]
    if not isinstance(phl, dict) or not all(isinstance(k, str) and _pct(v, 10, hi) for k, v in phl.items()):
        return "providerHighestLimit values must be 10..highestLimit in steps of 5"
    if type(r["spareMovable"]) is not bool:
        return "spareMovable must be true or false"
    return _validate_order(r["sortKeys"], r["spareOrder"])


def _distinct_strs(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v) and len(set(v)) == len(v)


def _validate_order(keys: Any, order: Any) -> str | None:
    if not (_distinct_strs(keys) and keys and set(keys) <= set(SORT_KEYS)):
        return f"sortKeys must be distinct keys from {list(SORT_KEYS)}"
    if not (isinstance(order, list) and 1 <= len(order) <= 6):
        return "spareOrder must list 1 to 6 entries"
    seen: set[str] = set()
    for e in order:
        key = e.get("key") if isinstance(e, dict) else None
        if key not in SORT_KEYS or key in seen:
            return "spareOrder entries need distinct known keys"
        seen.add(key)
        if key not in keys:
            return f"spareOrder uses {key}, which is not allowed for this group"
        if key in DIR_KEYS:
            if set(e) != {"key", "dir"} or e["dir"] not in ("asc", "desc"):
                return f"spareOrder {key} needs dir asc or desc and nothing else"
        elif set(e) != {"key", "rank"} or not _distinct_strs(e["rank"]):
            return f"spareOrder {key} needs a rank list of distinct names and nothing else"
        elif key == "planType" and not set(e["rank"]) <= set(PLAN_TYPES):
            return "spareOrder planType ranks unknown plan types"
    return None


def validate_order(keys: Any, order: Any) -> str | None:
    """A spare order alone against a group's allowed `sortKeys` (the group admin's settings route); None when valid."""
    return _validate_order(keys, order)


def parse(raw: str | None, last_valid: dict[str, Any] | None, defaults: dict[str, Any] | None = None) -> Parsed:
    base = dict(defaults or DEFAULTS)
    fallback = last_valid if last_valid is not None else base
    if raw is None or raw.strip() == "":
        return Parsed(base)
    try:
        value = json.loads(raw)
    except ValueError:
        return Parsed(fallback, "keyconnect.sharing is not valid JSON")
    if not isinstance(value, dict):
        return Parsed(fallback, "keyconnect.sharing must be a JSON object")
    merged = {**base, **value}
    error = validate(merged)
    return Parsed(fallback, error) if error else Parsed(merged)
