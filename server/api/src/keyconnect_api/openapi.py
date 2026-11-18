"""Export the OpenAPI contract: `uv run python -m keyconnect_api.openapi` writes `server/api/openapi.json`.

The desktop app's Rust client is generated from that file (D15); a test keeps it equal to the app.
"""

import json
import pathlib

from fastapi import FastAPI

from .app import create_app

OUT = pathlib.Path(__file__).resolve().parents[2] / "openapi.json"


def render(app: FastAPI) -> str:
    return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main() -> int:
    OUT.write_text(render(create_app()))
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
