# server/plugin

`keyconnect-plugin` wheel, installed `--no-deps` into the official LiteLLM image (design D1).
Extension points only: `CustomLogger` hooks + the routing strategy. Also imported by keyconnect-api
(workspace dependency) for the ledger and event contracts. Tests: `uv run pytest server/plugin`.
Contract rules: `docs/architecture.md`.

| File | Purpose |
|---|---|
| `pyproject.toml` | Wheel metadata. No runtime deps; dev group pins `litellm[proxy]==1.109.1` to match the image, plus `fakeredis[lua]`. |
| `src/keyconnect_plugin/__init__.py` | Package marker, `__version__`. |
| `src/keyconnect_plugin/clock.py` | `now(redis_client=None)`; adds redis-kc `kc:test:clock_offset_ms` when `KEYCONNECT_TEST_CLOCK=1`. Shared by plugin and api. |
| `src/keyconnect_plugin/events.py` | Event contract: streams `kc:stream:requests` / `kc:stream:signals`, group `keyconnect-api`, `RequestEvent` and `Signal` (flat `to_fields`/`from_fields`, `v`), enums `Source`, `Origin`, `StatusClass`, `Dialect`; pub/sub `Channel`; SSE `AppEventType`, `AppEvent.to_sse()`. |
| `src/keyconnect_plugin/ledger/__init__.py` | Package marker. |
| `src/keyconnect_plugin/ledger/keys.py` | redis-kc key contract: one builder per key, `SPECS` (pattern, type, TTL, writer, readers, durable, doc), Lua op signatures `OPS`. |
| `src/keyconnect_plugin/ledger/ops.py` | `Ledger(redis)`: async wrappers of the Lua ops (`reserve` (atomic re-check: `RoomTaken` when holds grew past the decision's slack), `heartbeat`, `release`, `settle`, `actual_cost` (actual cost replaces the list price in the spend), `reap`, `observe_window`, `cooldown`, `cooldown_clear`, `pin`, `unpin`, `mirror_apply`); redis errors -> `LedgerUnavailable`. |
| `src/keyconnect_plugin/ledger/lua/_lib.lua` | Shared Lua helpers (split, hold entry parse, drop a hold on another account), prepended to every op. |
| `src/keyconnect_plugin/ledger/lua/kc_*.lua` | One atomic op each, KEYS/ARGV as in `keys.OPS` (reservations, cooldown doubling/clamp, window + tokens-per-percent, pins, mirror batch). |
| `src/keyconnect_plugin/quota.py` | Gate maths, pure: `Account`/`Window`/`Hold`/`Gift` view; estimates, attribution, taper, pace (nearest-rank p90), leftovers, `gift_release` (unused gift released near the reset; `unused_gifts` reserves the rest, receiver pace in `Gift.pace`), `request_multiplier` + `Account.request_pct` (request plans: definition multiplier of the allowance, unknown model = highest, estimate), concurrency slots, staleness, refresh failing; gates `owner_may`, `gift_may`, `spare_may`, `pinned_may`; `spare_headroom`, `next_open_ms`. |
| `src/keyconnect_plugin/gemini_code_assist.py` | CustomLLM `kc_gemini_code_assist` (`handler`): Google AI Pro via Code Assist (`/v1internal:generateContent`, `:streamGenerateContent?alt=sse`, Bearer token, body `{model, project, request}`, answers in `{response}`); reuses LiteLLM's Gemini transform; project from `extra_body.project` else `:loadCodeAssist` (cached); carries thought signatures across the `/v1/messages` adapter. Seam `transport`. |
| `src/keyconnect_plugin/servedmap.py` | Served map contract: `sentinel`/`check`/`version_of` (`kc_map_version`), `extract` + `main` = `model-map-init` (bundled map -> `<dir>/<digest>/base.json`, `current.json`). |
| `src/keyconnect_plugin/capabilities.py` | Capability table (family = model prefix): Responses item / content types per family (native `openai`, `github-copilot`, `moonshotai`; bridged others), `check` (400 naming the type), ignorable-fields allowlist `apply_ignorable` (spike 2.7, debug log), `drift(table, catalog)`. Called by the pre-call hook. |
| `src/keyconnect_plugin/aliases.py` | Bare model ids: `candidates`, `resolve(model, known)` -> prefixed id or candidate list. |
| `src/keyconnect_plugin/routing.py` | `decide(Snapshot, model, deployments, now, degraded, excluded)`: 404 / pin keep-or-move (same family) / queue walk (own, gift, spare by headroom then pins) / 429 with Retry-After; `hold_slack` (how far others' holds may grow before the reserve, 7.52). |
| `src/keyconnect_plugin/state.py` | `load_caller`, `load` (pipelined redis-kc reads -> `Snapshot`), `Copy` (30 s in-memory copy for degraded mode). |
| `src/keyconnect_plugin/convkey.py` | Conversation hash: prompt_cache_key, session headers, metadata.user_id, else key + first user message. |
| `src/keyconnect_plugin/failure.py` | `refusal()` (ProxyException with `x-keyconnect-origin`), `classify()` origin/status class/cooldown/refresh (spike 2.9), `retryable()` (gateway retry only for provider 401/408/429/5xx/timeout), `check_reset` anomaly log. |
| `src/keyconnect_plugin/guard.py` | Output guard: `is_empty(response)`, `StreamWatch` (spike 2.14); `unrepresentable(event_or_answer, dialect)` names a Responses item the Chat/Messages client has no form for (LiteLLM's Responses -> chat bridge drops it), `unrepresentable_refusal` = 502 `keyconnect_unrepresentable_item` (4.19). |
| `src/keyconnect_plugin/hooks.py` | `KeyConnectHandler` (`proxy_handler_instance`, `litellm_settings.callbacks`): install check, pre-call context (bare model id -> prefixed via `aliases` over the served catalog of the served families, ambiguous = 404), strategy `route()` (decide + atomic reserve, decided again when concurrent holds took the room; a refusal or a non-retryable provider answer is final: re-raised when LiteLLM's retry re-invokes the strategy), deployment failure cooldowns/refresh asks, settle/release, passive quota from response headers (`quota_headers` -> window snapshot + `window` signal), request events, stream + non-stream guard, `actual_cost()` (later actual cost -> spend + `actual_cost` signal; `usage.cost` in the answer settles directly). Installs `thinking_guard` at import. Streams capped at `STREAM_TOTAL_S` (600 s total: provider timeout, back-off; a terminal chunk ends the cap; before the first chunk, which LiteLLM's router reads itself, a pre-call timer cancels the request); first byte 120 s = `router_settings.stream_timeout`. Disconnect release runs in its own task (`_finish_detached`). Deployment-level success/streaming hooks note an unrepresentable upstream item (`dropped`, by call id); the success hook and the stream's terminal chunk refuse with it (4.19). |
| `src/keyconnect_plugin/thinking_guard.py` | D2: turns off LiteLLM's /v1/messages strip-thinking-and-resend retry on an invalid-thinking 400 (internal touchpoint `BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error`). |
| `src/keyconnect_plugin/logscrub.py` | WP-websec (E165): log record factory, installed by the hooks import; replaces provider error text after `<Name>Exception - ` / `Error code: NNN - ` (to the next blank line) with `[provider message redacted]` in messages and a precomputed `exc_text` (LiteLLM's JsonFormatter uses it). Every logger and handler, records never dropped. |
| `src/keyconnect_plugin/ledger/client.py` | `connect()` / `connect_sync()` from `KEYCONNECT_REDIS_URL` (default `redis://redis-kc:6379/0`), 500 ms timeout, `LedgerUnavailable`. |
| `tests/unit/test_smoke.py` | L1 exemplar: imports against the pinned litellm. |
| `tests/unit/test_gemini_code_assist.py` | Code Assist CustomLLM via `litellm.acompletion` / `anthropic.messages`: wrapping, unwrapping, stream, project lookup, 429, signatures round-trip (D2). |
| `tests/unit/test_servedmap.py` | Served map sentinel, missing map raises at proxy boot, model-map-init extraction keyed by digest. |
| `tests/unit/conftest.py` | `redis_kc` (fakeredis + Lua), `ledger`, `seed` (write mirror state like keyconnect-api). |
| `tests/unit/test_ledger_ops.py` | Lua ops: reservations, cooldown rules, tokens per percent, pins, mirror batch. |
| `tests/unit/test_quota_gate.py` | Gate maths scenarios (group 7) and refresh failing (3.28). |
| `tests/unit/test_quota_gift_release.py` | Unused gift released near the reset (share-requests; E287/E288 maths). |
| `tests/unit/test_routing.py` | Routing over redis-kc: group isolation, allow-list, queue, pins, family failover, degraded, hold slack. |
| `tests/unit/test_failure_guard.py` | Failure classification, anomaly log, output guard detection, unrepresentable items. |
| `tests/unit/test_hooks.py` | Handler end to end with a stub router: reserve, settle, guard, disconnect, refusals, cooldowns, retry rules, passive quota headers, 600 s stream cap, unrepresentable items (4.19). |
| `tests/unit/test_touchpoints.py` | LiteLLM touchpoints (architecture.md section 5) and overridden `CustomLogger` hooks exist in the installed LiteLLM; a removed one is named (4.32). |
| `tests/unit/test_quota_requests.py` | Request plans (Copilot): multiplier reservations, settle, attribution, unknown model at the highest multiplier (7.8, 7.45). |
| `tests/unit/test_thinking_guard.py` | `thinking_guard` installed by the hooks import; invalid-thinking 400s not retried, other reasons unchanged. |
| `tests/unit/test_logscrub.py` | `logscrub`: provider text redacted from message and stacktrace (later-attached handler, JSON-style formatter), other lines unchanged, idempotent install. |
| `tests/unit/test_capabilities.py` | Capability table: unsupported/unknown types named (E182), pi shapes pass, chat parts, ignorable fields, drift (E183) incl. against the pinned catalog. |
| `tests/unit/test_contracts.py` | Key registry unique and buildable, ops reference known keys, event and signal round trips, version guard, SSE frame. |
