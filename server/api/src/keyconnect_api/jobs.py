"""One-shot jobs run by compose before the services start (design D16).

`migrate` applies KeyConnect's schema (`alembic upgrade head` against KEYCONNECT_DATABASE_URL);
`model-map-init` writes the served model map base (D3, WP-gateway; still a no-op).
"""

import os
import sys

from .db.migrate import upgrade_head

JOBS = ("migrate", "model-map-init")


def _migrate() -> int:
    url = os.environ.get("KEYCONNECT_DATABASE_URL")
    if not url:
        print("migrate: KEYCONNECT_DATABASE_URL is not set", file=sys.stderr)
        return 1
    upgrade_head(url)
    print("migrate: schema at head")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in JOBS:
        print(f"usage: python -m keyconnect_api.jobs {{{'|'.join(JOBS)}}}", file=sys.stderr)
        return 2
    if args[0] == "migrate":
        return _migrate()
    print("model-map-init: no served model map yet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
