# server/plugin

`keyconnect-plugin` wheel, installed `--no-deps` into the official LiteLLM image (design D1).
Extension points only: `CustomLogger` hooks + the routing strategy. Tests: `uv run pytest server/plugin`.

| File | Purpose |
|---|---|
| `pyproject.toml` | Wheel metadata. No runtime deps; dev group pins `litellm[proxy]==1.109.1` to match the image. |
| `src/keyconnect_plugin/__init__.py` | Package marker, `__version__`. |
| `src/keyconnect_plugin/clock.py` | `now(redis_client=None)`; adds redis-kc `kc:test:clock_offset_ms` when `KEYCONNECT_TEST_CLOCK=1`. Shared by plugin and api. |
| `tests/unit/` | L1 pytest. `test_smoke.py` is the exemplar. |
