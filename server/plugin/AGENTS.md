# server/plugin

`keyconnect-plugin` wheel, installed `--no-deps` into the official LiteLLM image (design D1).
Extension points only: `CustomLogger` hooks + the routing strategy. Also imported by keyconnect-api
(workspace dependency) for the ledger and event contracts. Tests: `uv run pytest server/plugin`.
Contract rules: `docs/architecture.md`.

| File | Purpose |
|---|---|
| `pyproject.toml` | Wheel metadata. No runtime deps; dev group pins `litellm[proxy]==1.109.1` to match the image. |
| `src/keyconnect_plugin/__init__.py` | Package marker, `__version__`. |
| `src/keyconnect_plugin/clock.py` | `now(redis_client=None)`; adds redis-kc `kc:test:clock_offset_ms` when `KEYCONNECT_TEST_CLOCK=1`. Shared by plugin and api. |
| `src/keyconnect_plugin/events.py` | Event contract: streams `kc:stream:requests` / `kc:stream:signals`, group `keyconnect-api`, `RequestEvent` and `Signal` (flat `to_fields`/`from_fields`, `v`), enums `Source`, `Origin`, `StatusClass`, `Dialect`; pub/sub `Channel`; SSE `AppEventType`, `AppEvent.to_sse()`. |
| `src/keyconnect_plugin/ledger/__init__.py` | Package marker. |
| `src/keyconnect_plugin/ledger/keys.py` | redis-kc key contract: one builder per key, `SPECS` (pattern, type, TTL, writer, readers, durable, doc), Lua op signatures `OPS`. |
| `src/keyconnect_plugin/ledger/client.py` | `connect()` / `connect_sync()` from `KEYCONNECT_REDIS_URL` (default `redis://redis-kc:6379/0`), 500 ms timeout, `LedgerUnavailable`. |
| `tests/unit/test_smoke.py` | L1 exemplar: imports against the pinned litellm. |
| `tests/unit/test_contracts.py` | Key registry unique and buildable, ops reference known keys, event and signal round trips, version guard, SSE frame. |
