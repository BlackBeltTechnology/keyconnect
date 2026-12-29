"""Dependency audit gate of the release workflow: reads osv-scanner JSON (uv.lock, Cargo.lock, package-lock.json)
and fails on any HIGH or CRITICAL vulnerability (CVSS >= 7.0, or an advisory labelled high/critical without a
score). Moderate and low pass. One narrow exception list (UNFIXABLE): advisories for which no fixed release exists.
Usage: audit_gate.py osv.json"""

import json
import sys

HIGH = 7.0

# (ecosystem, package, version) -> (advisory ids, why). An entry holds for exactly that version and those advisories,
# and stops by itself as soon as an advisory names a fixed version.
UNFIXABLE = {
    ("PyPI", "orjson", "3.13.0"): (
        {"GHSA-8w9h-qcf8-jg86", "GHSA-gxwc-9pfr-x84p", "GHSA-x24x-6cph-g679"},
        "no fixed release (3.13.0 is the newest); orjson comes only from the pinned, unmodified LiteLLM 1.109.1",
    ),
}


def severe(group: dict) -> bool:
    raw = str(group.get("max_severity") or "").strip().lower()
    if raw in ("high", "critical"):
        return True
    try:
        return float(raw) >= HIGH
    except ValueError:
        return False


def fixed(pkg: dict, ids: list[str]) -> bool:
    name = pkg.get("package", {}).get("name")
    return any(
        "fixed" in event
        for v in pkg.get("vulnerabilities") or []
        if v.get("id") in ids
        for a in v.get("affected") or []
        if a.get("package", {}).get("name") == name
        for r in a.get("ranges") or []
        if r.get("type") != "GIT"  # a fix commit is not a release
        for event in r.get("events") or []
    )


def findings(report: dict) -> tuple[list[str], list[str]]:
    """(blocking findings, excepted findings with their reason)."""
    out, excepted = [], []
    for result in report.get("results") or []:
        for pkg in result.get("packages") or []:
            p = pkg.get("package", {})
            for g in pkg.get("groups") or []:
                if severe(g):
                    ids = g.get("ids") or []
                    key = (p.get("ecosystem"), p.get("name"), p.get("version"))
                    line = f"{' '.join(map(str, key))}: {','.join(ids)} ({g['max_severity']})"
                    known, why = UNFIXABLE.get(key, (set(), ""))
                    if known.intersection(ids) and not fixed(pkg, ids):
                        excepted.append(f"excepted {line}: {why}")
                    else:
                        out.append(line)
    return out, excepted


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        hits, excepted = findings(json.load(f))
    print("".join(f"{x}\n" for x in excepted), end="")
    print("\n".join(hits) or "audit: no high or critical vulnerability")
    sys.exit(1 if hits else 0)
