"""Schema coverage meta-test helpers (protocol-conformance "Schema coverage meta-test", 4.22).

Every type of the dialect schema (the Responses input item types of the OpenAI SDK pinned with LiteLLM) must
declare an outcome per target class and be exercised by the conformance test for that outcome.
"""

from collections.abc import Iterable, Mapping

from keyconnect_plugin import capabilities as cap


def outcomes() -> dict[str, dict[str, str]]:
    """type -> {target class -> outcome}: native families pass every type through; bridged families take the
    bridged types and refuse the rest with 400 (capability table)."""
    return {
        t: {"native": "passthrough", "bridged": "bridged" if t in cap.BRIDGED_ITEMS else "rejected"}
        for t in cap.RESPONSES_ITEMS
    }


def gaps(
    schema: Iterable[str], declared: Mapping[str, Mapping[str, str]], tested: Mapping[str, Iterable[str]]
) -> list[str]:
    """Sorted problems: a schema type with no declared outcome, or whose outcome's test does not exercise it."""
    covered = {o: set(ts) for o, ts in tested.items()}
    out = []
    for t in sorted(set(schema)):
        if not declared.get(t):
            out.append(f"{t}: no outcome")
            continue
        for target, outcome in sorted(declared[t].items()):
            if t not in covered.get(outcome, set()):
                out.append(f"{t}: {target} {outcome} has no test")
    return out
