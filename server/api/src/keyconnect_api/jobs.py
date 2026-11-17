"""One-shot jobs run by compose before the services start (design D16).

`migrate` applies KeyConnect's schema; `model-map-init` writes the served model map (D3).
Both are filled in by the groups that own them; until then they only report there is nothing to do.
"""

import sys

JOBS = {
    "migrate": "no KeyConnect migrations yet",
    "model-map-init": "no served model map yet",
}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in JOBS:
        print(f"usage: python -m keyconnect_api.jobs {{{'|'.join(JOBS)}}}", file=sys.stderr)
        return 2
    print(f"{args[0]}: {JOBS[args[0]]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
