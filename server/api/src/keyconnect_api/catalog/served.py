"""The live served model map (LiteLLM cost-map shape, keyed by model id) as seen by this process.

`lookup` answers `/v1/models` metadata; an id missing from the map is "unknown" (None fields). The catalog
job installs each new map with `install`.
"""

from typing import Any

_map: dict[str, dict[str, Any]] = {}


def install(payload: dict[str, dict[str, Any]]) -> None:
    _map.clear()
    _map.update(payload)


def lookup(model_id: str) -> dict[str, Any] | None:
    """Entry for a prefixed id (`anthropic/claude-sonnet-4-5`), falling back to LiteLLM's bare key."""
    return _map.get(model_id) or _map.get(model_id.split("/", 1)[-1])
