"""Writes the spike's served model map: the pinned LiteLLM bundled map plus extra entries.

Served by the `spike-map` service of ops/compose.spike-1.yaml at http://spike-map:8000/map.json
(LITELLM_MODEL_COST_MAP_URL). Run `uv run python tests/spikes/router/mapgen.py` once before `up`.
"""

import json
import os
import pathlib

import litellm

MAP_DIR = pathlib.Path(__file__).parent / ".map"
BACKUP = pathlib.Path(litellm.__file__).parent / "model_prices_and_context_window_backup.json"


def write_map(extra: dict | None = None, version: str = "spike-0") -> pathlib.Path:
    data = json.loads(BACKUP.read_text())
    data["kc_map_version"] = {"litellm_provider": "openai", "mode": "chat", "kc_version": version}
    data.update(extra or {})
    MAP_DIR.mkdir(exist_ok=True)
    tmp = MAP_DIR / "map.json.tmp"
    tmp.write_text(json.dumps(data))
    os.replace(tmp, MAP_DIR / "map.json")
    return MAP_DIR / "map.json"


def price(per_token_in: float, per_token_out: float) -> dict:
    return {
        "litellm_provider": "openai",
        "mode": "chat",
        "input_cost_per_token": per_token_in,
        "output_cost_per_token": per_token_out,
        "max_input_tokens": 100000,
        "max_output_tokens": 8000,
        "max_tokens": 8000,
    }


if __name__ == "__main__":
    print(write_map())
