#!/usr/bin/env python3
"""`docker compose ps -a --format json` (stdin; one JSON object per line, or one array in older Compose) → the
engine's status JSON. argv[1]: the module's services. Healthy = every service running and, if it has a health
check, healthy."""

import json
import sys


def main() -> None:
    want = sys.argv[1].split()
    text = sys.stdin.read().strip()
    rows = json.loads(text) if text.startswith("[") else [json.loads(line) for line in text.splitlines() if line]
    by = {r.get("Service"): r for r in rows}
    bad = []
    for s in want:
        r = by.get(s)
        if r is None:
            bad.append(f"{s}: not created")
        elif r.get("State") != "running":
            bad.append(f"{s}: {r.get('State')} {r.get('Status', '')}".strip())
        elif r.get("Health") not in ("", None, "healthy"):
            bad.append(f"{s}: {r.get('Health')}")
    detail = "; ".join(bad) if bad else ", ".join(f"{s} running" for s in want)
    print(json.dumps({"healthy": not bad, "detail": detail}))


if __name__ == "__main__":
    main()
