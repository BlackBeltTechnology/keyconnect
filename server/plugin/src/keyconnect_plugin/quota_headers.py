"""Provider rate-limit response headers -> window readings (quota "Window snapshots from headers and usage
endpoints"; owned by WP-accounts, called by the success hook). Pure; never raises on provider input.

`kind` is the provider definition's `quota.headers`:
- `anthropic_unified`: `anthropic-ratelimit-unified-{5h,7d}-utilization` (fraction 0..1) and `-reset`
  (epoch seconds).
- `codex`: `x-codex-{primary,secondary}-used-percent` (0..100), `-window-minutes`, and
  `-reset-after-seconds` or `-reset-at` (epoch seconds).
A window with a missing or malformed value is skipped (its snapshot stays as it was).
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass

_CLAUDE = {"5h": 5 * 3600, "7d": 7 * 86400}


@dataclass(frozen=True)
class WindowReading:
    window: str  # 5h, 7d, 45m, ...: the `kc:win:{account}:{window}` name
    used_pct: float  # 0..100
    reset_ms: int
    length_s: int


def _num(v: str | None) -> float | None:
    try:
        x = float(v) if v is not None else None
    except ValueError:
        return None
    return x if x is not None and math.isfinite(x) and x >= 0 else None


def _pct(x: float) -> float:
    return min(round(x, 4), 100.0)


def _name(length_s: int) -> str:
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if length_s % size == 0:
            return f"{length_s // size}{unit}"
    return f"{length_s}s"


def _claude(h: Mapping[str, str]) -> list[WindowReading]:
    out = []
    for w, length in _CLAUDE.items():
        used = _num(h.get(f"anthropic-ratelimit-unified-{w}-utilization"))
        reset = _num(h.get(f"anthropic-ratelimit-unified-{w}-reset"))
        if used is not None and reset is not None:
            out.append(WindowReading(w, _pct(used * 100), int(reset * 1000), length))
    return out


def _codex(h: Mapping[str, str], now_ms: int) -> list[WindowReading]:
    out = []
    for which in ("primary", "secondary"):
        p = f"x-codex-{which}-"
        used, minutes = _num(h.get(p + "used-percent")), _num(h.get(p + "window-minutes"))
        after, at = _num(h.get(p + "reset-after-seconds")), _num(h.get(p + "reset-at"))
        reset_ms = now_ms + int(after * 1000) if after is not None else int(at * 1000) if at is not None else None
        if used is None or not minutes or reset_ms is None:
            continue
        length = int(minutes * 60)
        out.append(WindowReading(_name(length), _pct(used), reset_ms, length))
    return out


def parse(kind: str | None, headers: Mapping[str, str], now_ms: int) -> list[WindowReading]:
    h = {k.lower(): v for k, v in headers.items()}
    if kind == "anthropic_unified":
        return _claude(h)
    if kind == "codex":
        return _codex(h, now_ms)
    return []
