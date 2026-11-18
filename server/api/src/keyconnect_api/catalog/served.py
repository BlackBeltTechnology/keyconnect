"""The live served model map (LiteLLM cost-map shape, keyed by model id) as seen by this process.

`lookup` answers `/v1/models` metadata; an id missing from the map is "unknown" (None fields). The catalog
runtime installs each new live map with `install`; `body` is what `LITELLM_MODEL_COST_MAP_URL` serves.
"""

import json
from typing import Any

from keyconnect_plugin import servedmap

_map: dict[str, dict[str, Any]] = {}
_body: dict[str, bytes] = {}


def install(payload: dict[str, dict[str, Any]]) -> None:
    _map.clear()
    _map.update(payload)
    _body.clear()


def version() -> str | None:
    return servedmap.version_of(_map)


def body() -> bytes:
    if "v" not in _body:
        _body["v"] = json.dumps(_map).encode()
    return _body["v"]


def lookup(model_id: str) -> dict[str, Any] | None:
    """Entry for a prefixed id (`anthropic/claude-sonnet-4-5`), falling back to LiteLLM's bare key."""
    return _map.get(model_id) or _map.get(model_id.split("/", 1)[-1])
