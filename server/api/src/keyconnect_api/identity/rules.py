"""Sharing rules: Keycloak group attribute `keyconnect.sharing` validated over realm defaults (litellm-admin).

Percents are integers in steps of 5: 10 <= highestLimit <= 100, defaultLimit <= highestLimit,
5 <= biggestGift <= highestLimit, providerHighestLimit values 10..highestLimit; askExpiryDays 1..30;
leftoverMargin 0..50. Missing fields take the realm defaults. Any invalid value rejects the whole value:
the last valid rules (or the defaults when none exist) stay in force and `error` says why (the caller
logs it and raises an operator alert).
"""

import json
from dataclasses import dataclass
from typing import Any

ATTRIBUTE = "keyconnect.sharing"
DEFAULTS: dict[str, Any] = {
    "highestLimit": 80,
    "defaultLimit": 50,
    "biggestGift": 50,
    "leftoverMargin": 10,
    "askExpiryDays": 7,
    "providerHighestLimit": {},
}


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
    return None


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
