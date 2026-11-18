"""Group state from a user's Keycloak group paths (identity: exactly one group, no nesting).

Membership in a subgroup also counts its parents, so "/platform/infra" alone is two groups.
"""

from typing import Literal

GroupState = Literal["one", "none", "many"]


def derive_state(paths: dict[str, str]) -> tuple[GroupState, str | None]:
    """`paths`: direct group id -> Keycloak path. Returns (state, group id iff state == "one")."""
    counted: set[str] = set()
    for path in paths.values():
        parts = [p for p in path.split("/") if p]
        counted.update("/".join(parts[: i + 1]) for i in range(len(parts)))
    if not counted:
        return "none", None
    if len(counted) == 1:
        return "one", next(iter(paths))
    return "many", None
