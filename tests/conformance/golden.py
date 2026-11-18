"""Golden fixture replay and direct-versus-proxy parity comparators (protocol-conformance "Golden fixtures from real
clients", "Nightly direct-versus-proxy parity").

- `diff(expected, actual)`: every differing field path (`usage.output_tokens`, `output[1].type`, ...); a list whose
  items are the same but reordered is reported once as `<path>: item order`. `check_replay` fails the suite with
  all paths.
- `parity(request_id, direct, proxy)`: compares the item shape only (types in order, and per item whether it
  carries a signature / encrypted reasoning); text differences are expected between two live answers and ignored.
"""

import json
from typing import Any

SIGNED = ("signature", "encrypted_content")


def _key(x: Any) -> str:
    return json.dumps(x, sort_keys=True)


def diff(expected: Any, actual: Any, path: str = "") -> list[str]:
    if isinstance(expected, dict) and isinstance(actual, dict):
        out: list[str] = []
        for k in sorted(set(expected) | set(actual)):
            p = f"{path}.{k}" if path else str(k)
            if k not in actual:
                out.append(f"{p}: missing")
            elif k not in expected:
                out.append(f"{p}: unexpected")
            else:
                out += diff(expected[k], actual[k], p)
        return out
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) == len(actual) and expected != actual:
            if sorted(map(_key, expected)) == sorted(map(_key, actual)):
                return [f"{path}: item order"]
        if len(expected) != len(actual):
            return [f"{path}: {len(expected)} items, got {len(actual)}"]
        return [x for i, (e, a) in enumerate(zip(expected, actual, strict=True)) for x in diff(e, a, f"{path}[{i}]")]
    return [] if expected == actual else [f"{path}: {expected!r} != {actual!r}"]


def check_replay(name: str, expected: Any, actual: Any) -> None:
    d = diff(expected, actual)
    assert not d, f"golden fixture {name} differs:\n" + "\n".join(d)


def _shape(items: list[dict]) -> list[tuple[str, bool]]:
    def signed(it: dict) -> bool:
        if any(it.get(k) for k in SIGNED):
            return True
        return any(isinstance(c, dict) and any(c.get(k) for k in SIGNED) for c in it.get("content") or [])

    return [(str(it.get("type")), signed(it)) for it in items]


def parity(request_id: str, direct: list[dict], proxy: list[dict]) -> list[str]:
    d, p = _shape(direct), _shape(proxy)
    if d == p:
        return []
    if [t for t, _ in d] == [t for t, _ in p]:
        return [
            f"{request_id}: output[{i}] ({d[i][0]}) signature {'missing' if d[i][1] else 'extra'} on proxy"
            for i in range(len(d))
            if d[i] != p[i]
        ]
    if sorted(t for t, _ in d) == sorted(t for t, _ in p):
        return [f"{request_id}: item order {[t for t, _ in d]} direct vs {[t for t, _ in p]} proxy"]
    return [f"{request_id}: item types {[t for t, _ in d]} direct vs {[t for t, _ in p]} proxy"]
