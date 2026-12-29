"""Dependency audit gate of the release workflow: reads osv-scanner JSON (uv.lock, Cargo.lock, package-lock.json)
and fails on any HIGH or CRITICAL vulnerability (CVSS >= 7.0, or an advisory labelled high/critical without a
score). Moderate and low pass. Usage: audit_gate.py osv.json"""

import json
import sys

HIGH = 7.0


def severe(group: dict) -> bool:
    raw = str(group.get("max_severity") or "").strip().lower()
    if raw in ("high", "critical"):
        return True
    try:
        return float(raw) >= HIGH
    except ValueError:
        return False


def findings(report: dict) -> list[str]:
    out = []
    for result in report.get("results") or []:
        for pkg in result.get("packages") or []:
            p = pkg.get("package", {})
            for g in pkg.get("groups") or []:
                if severe(g):
                    ids = ",".join(g.get("ids") or [])
                    out.append(f"{p.get('ecosystem')} {p.get('name')} {p.get('version')}: {ids} ({g['max_severity']})")
    return out


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        hits = findings(json.load(f))
    print("\n".join(hits) or "audit: no high or critical vulnerability")
    sys.exit(1 if hits else 0)
