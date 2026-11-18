"""`X-KeyConnect-App` check for `/api/app/*`: below `minAppVersion`, missing or malformed -> 426.

Versions are ordered by semver precedence (pre-releases below their release: 1.0.0-rc.1 < 1.0.0; build
metadata ignored). Update manifest and update files never call this, so an old app can still update.
"""

import re

HEADER = "X-KeyConnect-App"
_SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


def _key(v: str) -> tuple | None:
    m = _SEMVER.match(v.strip())
    if not m:
        return None
    core = (int(m[1]), int(m[2]), int(m[3]))
    if m[4] is None:
        return (core, 1, ())
    ids = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in m[4].split("."))
    return (core, 0, ids)


def valid(v: str) -> bool:
    return _key(v) is not None


def below(version: str | None, minimum: str) -> bool:
    """True when the app must update: header missing, malformed, or lower than `minimum`."""
    have = _key(version) if version else None
    need = _key(minimum)
    if have is None:
        return True
    return need is not None and have < need
