"""Bare model ids (gateway-runtime "Bare model ids"): a bare id maps to its provider-prefixed id when exactly
one provider family lists it; an ambiguous bare id is refused naming the prefixed candidates."""

from collections.abc import Iterable


def candidates(model: str, known: Iterable[str]) -> list[str]:
    """Prefixed ids for `model`: itself if prefixed or known, else every `<family>/<model>` in `known`."""
    known = set(known)
    if "/" in model or model in known:
        return [model]
    return sorted(k for k in known if k.split("/", 1)[-1] == model and "/" in k)


def resolve(model: str, known: Iterable[str]) -> str | list[str]:
    """The prefixed id, or the sorted candidate list when it is not exactly one (empty = unknown)."""
    found = candidates(model, known)
    return found[0] if len(found) == 1 else found
