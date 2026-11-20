"""Served model cost map contract (gateway-runtime D3). WP-gateway.

- `sentinel(version)`: the `kc_map_version` entry keyconnect-api adds to every map it serves.
- `check(model_cost)`: the plugin refuses to run on any other map (LiteLLM's bundled one, GitHub's).
- `python -m keyconnect_plugin.servedmap <dir>` (`model-map-init`, run on the pinned LiteLLM image): copies the
  image's bundled `model_prices_and_context_window_backup.json` to `<dir>/<digest>/base.json` and records the
  digest in `<dir>/current.json` for keyconnect-api; also LiteLLM's provider list as `<dir>/<digest>/providers.json`
  (`providers.snapshot`, network blocked) for the generated provider definitions.
"""

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

KEY = "kc_map_version"
BUNDLED = "model_prices_and_context_window_backup.json"


class ServedMapMissing(RuntimeError):
    pass


def sentinel(version: str) -> dict[str, Any]:
    """A cost-map entry LiteLLM accepts as a model row; `kc_version` names the served map."""
    return {"litellm_provider": "openai", "mode": "chat", "kc_version": version}


def version_of(model_cost: dict[str, Any]) -> str | None:
    row = model_cost.get(KEY)
    return row.get("kc_version") if isinstance(row, dict) else None


def check(model_cost: dict[str, Any]) -> str:
    v = version_of(model_cost)
    if not v:
        raise ServedMapMissing(
            "the served model map is missing (no kc_map_version entry): LiteLLM loaded another map; "
            "check LITELLM_MODEL_COST_MAP_URL and keyconnect-api"
        )
    return v


def digest_of(image: str) -> str:
    """`repo@sha256:<hex>` -> `sha256-<hex>` (a path-safe key); a tag-only image keys by its name."""
    ref = image.rsplit("@", 1)[-1] if "@" in image else image
    return "".join(c if c.isalnum() or c in "-_." else "-" for c in ref)


def bundled_path() -> Path:
    spec = importlib.util.find_spec("litellm")
    if spec is None or not spec.submodule_search_locations:
        raise ServedMapMissing("litellm is not installed")
    return Path(next(iter(spec.submodule_search_locations))) / BUNDLED


def extract(out_dir: Path, digest: str, source: Path) -> Path:
    """Write `<out>/<digest>/base.json` (atomic) and `<out>/current.json`; returns the base path."""
    data = source.read_bytes()
    json.loads(data)  # refuse a broken bundled map
    target = out_dir / digest / "base.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)
    cur = out_dir / "current.json"
    cur_tmp = cur.with_suffix(".tmp")
    cur_tmp.write_text(json.dumps({"digest": digest, "sha256": hashlib.sha256(data).hexdigest()}))
    os.replace(cur_tmp, cur)
    return target


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m keyconnect_plugin.servedmap <dir>", file=sys.stderr)
        return 2
    image = os.environ.get("KC_LITELLM_IMAGE", "")
    if not image:
        print("model-map-init: KC_LITELLM_IMAGE is not set", file=sys.stderr)
        return 1
    from keyconnect_plugin import providers

    out = Path(args[0]) / digest_of(image)
    out.mkdir(parents=True, exist_ok=True)
    providers.write(out / "providers.json")  # before current.json names the digest
    path = extract(Path(args[0]), digest_of(image), bundled_path())
    print(f"model-map-init: base map and provider list at {path.parent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
