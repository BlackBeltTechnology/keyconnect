"""Group state from a user's Keycloak group paths (identity: exactly one group, no nesting).

Membership in a subgroup also counts its parents, so "/platform/infra" alone is two groups. A user in two or more
groups whose `keyconnect.homeGroup` attribute names one of their direct groups has that group as home (state "one");
their other direct groups are ask-only (see `store.ask_groups`).
"""

from typing import Literal

GroupState = Literal["one", "none", "many"]


def derive_state(paths: dict[str, str], home: str | None = None) -> tuple[GroupState, str | None]:
    """`paths`: direct group id -> Keycloak path; `home`: the home group path. Returns (state, group id iff
    state == "one")."""
    counted: set[str] = set()
    for path in paths.values():
        parts = [p for p in path.split("/") if p]
        counted.update("/".join(parts[: i + 1]) for i in range(len(parts)))
    if not counted:
        return "none", None
    if len(counted) == 1:
        return "one", next(iter(paths))
    if home:
        want = "/" + home.strip().strip("/")
        for gid, path in paths.items():
            if "/" + path.strip("/") == want:
                return "one", gid
    return "many", None
