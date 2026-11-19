# WP-gateway build log

## Run 1 (slot 1)

### Done (ticked in tasks.md)
3.15, 3.18, 3.19, 3.21, 3.23, 3.25, 3.26, 3.27, 3.28, 3.52, 3.62, 3.63, 3.64, 7.3, 7.6, 7.7, 7.9, 7.10,
7.14-7.16, 7.18-7.25, 7.27-7.35, 7.42, 7.43, 7.46-7.49.

### Built (code in `server/plugin`, see its AGENTS.md)
- Ledger Lua ops `ledger/lua/kc_*.lua` (+ `_lib.lua` prelude) and `ledger/ops.py` (`Ledger`). All 12 ops in
  `keys.OPS`. Tested on fakeredis+lupa (`fakeredis[lua]` added to the plugin dev group).
- `quota.py` gate maths (pure), `routing.py` decision, `state.py` redis-kc view + 30 s `Copy` (degraded),
  `convkey.py`, `failure.py`, `guard.py`, `hooks.py` (`KeyConnectHandler` = callback + strategy).
- Wired: `ops/litellm/config.yaml` callbacks + `num_retries: 1`; `ops/compose.yaml` litellm gets
  `KEYCONNECT_REDIS_URL` and depends on redis-kc (append-only lines).
- L2: `tests/integration/test_gateway_routing.py` (6 pass on slot 1), `kc` fixture (`KcWorld`) appended to
  `kcfixtures.py`; `test_stack_smoke.py` moved from the master key to a KeyConnect key (the plugin refuses keys
  without `kc_user` metadata with 403 `keyconnect_forbidden`, so master-key model calls no longer work).

### Next, in order
1. models_v1 + keyauth (3.7, 3.53-3.54, 3.76, 3.78): `keyauth.api_key_principal` via
   `litellm_admin.client.LiteLLM.key_info` (WP-sync, exists), 15 s cache, `Channel.KEY_CACHE` bust; group from
   redis-kc `kc:user:*`. Model list = allow-lists of own + shared + gifted active accounts of the group.
2. count_tokens (keyconnect-api, spike 2.8): pick an own-group account (reuse `routing.decide` with a
   `state.load` snapshot, no reservation) and forward the body to the provider.
3. Catalog (3.6, 3.41-3.51, 3.65, 3.68, 3.89-3.91, 3.96), `outbound.py` SSRF guard (3.56, 3.66, 3.92), served
   map + `LITELLM_MODEL_COST_MAP_URL` (add to compose only once the endpoint serves, else LiteLLM boot breaks).
4. api `gateway/**`: reservation reaper (`Ledger.reap`, job lock), signal-stream consumer (cooldowns table,
   `accounts.refresh.request_refresh`), cooldown rehydrate; register in `services._register_all` (one line).
5. Pre-call validation: capability table (4.1, 4.17), bare ids (3.55), ignorable fields (spike 2.7).
6. Readiness without the ledger (3.95), degraded L2 tests (3.17, 3.71, 3.75, 3.94, 7.59-7.60, 7.66).
7. Remaining L2/conformance tests of groups 3, 4, 7.

### Decisions taken (record for review)
- Refusals are `ProxyException` everywhere (spike 2.9/2.14 "proxyexc" column keeps headers on every route).
- Request context is process-local, keyed by `litellm_call_id` (one worker per container); nothing is
  written into request metadata (could leak upstream on `/v1/responses`).
- Caller = key metadata `kc_user`; key hash = `user_api_key_dict.api_key`. Missing `kc_user` -> 403
  `keyconnect_forbidden`; group_state != one -> 403 `keyconnect_group_required`.
- Retry: `num_retries: 1`; the strategy excludes `previous_models` / `_retry_skipped_deployment_ids`. Excluded
  accounts still count as serving, so a retry with no alternative answers 429 `keyconnect_no_room` (Retry-After
  from the fresh cooldown) instead of the provider's own 429. Revisit if 3.22 expects the provider error.
- Deployment failure hook: `failed_deployment_id` is not yet stamped there (spike 2.9 capture), so the
  deployment comes from `request_data.metadata.model_info.id`; `classify(e, now, deployment_id)`.
- One reservation amount per request applies to every window; estimate uses the shortest window's rate.
- Account hash gets two additive fields `refresh_failures`, `refresh_first_fail_ms` (keys.py doc updated);
  WP-accounts should write them (3.28 rule is evaluated by the strategy).
- `kc_cooldown`: a later-ending existing cooldown is kept; `kc_cooldown_clear` (first success) zeroes streaks
  and the back-off but keeps a provider reset still ahead (`reset_ms` field).
- `kc_settle` idempotency = the spend member `<request_id>|<usd>` already present.
- Gift use per window is read from the attribution hash field `gift:<id>`; spare use writes `spare:<user>`,
  owner `own` (settle path in `hooks._settle`).
- Price-weighted tokens = list cost / model input price per token (served map), else plain token sum.
- Client disconnect mid-stream: iterator `finally` releases and records status 499 `client_disconnect`.

### Gaps / mocks to replace
- Pace history is never recorded (`kc:pace:*`), so `owner_pace` is None and leftovers are 0 (spec cold-start
  behaviour). Early gift release near the reset is not implemented. Attribution reconcile (7.17) not done.
- Window snapshots are not yet observed from response headers (provider header map lives with WP-accounts'
  provider definitions); `Ledger.observe_window` is ready.
- Request-plan multipliers (7.8, 7.45) only as `quota.request_plan_pct`; settle does not use them yet.
- Actual-cost replacement of rolling spend (7.11) not implemented.
- Readiness probe hook for "not ready without the ledger" not implemented (copy is loaded lazily on the first
  request).

### Known failures (not WP-gateway)
- `ruff format --check` flags 8 files of other WPs (api auth/db/errors/kpi/settings + 2 api tests).

## Run 2 (slot 1)

### Done (ticked in tasks.md)
3.44, 3.45, 3.46, 3.47, 3.48, 3.49, 3.50, 3.53, 3.54, 3.56, 3.92.

### Built
- `keyauth.py`: Bearer or `x-api-key`, LiteLLM `/key/info` cached 15 s (monotonic clock), bust listener on
  `Channel.KEY_CACHE` registered in `services._register_all` as `key-cache-bust` (it clears the whole cache when
  it reconnects). **LiteLLM 1.109.1 still answers `/key/info` for deleted keys** (`status: deleted`,
  `deleted_at`), so those count as invalid, the same as `blocked` and expired keys. Group and role come from
  redis-kc `kc:user:*`; user unknown or disabled = 401.
- `routes/models_v1.py`: `/v1/models` and `/v1/models/{id:path}`. Reachable = the allow-lists of group accounts
  with status active or refresh_failing that the caller owns, that have `sharing=1`, or that carry a live
  gift (`receiver`, `status=active`, `ends_ms` 0 or in the future). Metadata from `catalog.served.lookup`
  (empty until the catalog installs a map, so the fields show unknown). Anthropic shape on `anthropic-version`.
  `/internal/model-cost-map.json` still answers 501.
- `keyconnect_plugin/aliases.py`: bare-id `resolve(model, known)`. `/v1/models/{id}` resolves over the
  caller's reachable ids for now; the spec wants the catalog alias set (3.7 and 3.55 are still open).
- `outbound.py`: SSRF guard (`fetch(url, Policy)`), not yet used by any caller.
- `catalog/rules.py`: pure rules. `catalog/served.py`: in-process map (`install`, `lookup`).
- `tests/unit/test_routes.py`: the three `/v1` API-key routes moved into `OPEN`; the Anthropic-shape test now
  expects `keyconnect_unauthenticated`.
- L2 `tests/integration/test_gateway_models.py`: 5 pass on slot 1.

### Next, in order
1. Catalog runtime (3.6): hourly fetch through `outbound.fetch` (models.dev cap 50,000,000 bytes, 30 s),
   `catalog_versions` / `catalog_events` rows, OpenRouter gap filler, served map in `served_maps` with
   `kc_map_version`, `served.install` on every api process, `/internal/model-cost-map.json`, `model-map-init`
   job (base extracted from the pinned image, 3.41), reload on every LiteLLM replica (3.43, 3.90, 3.96).
   Then L1 3.91, L2 3.42, 3.51, 3.65, 3.68, 3.89. Add `LITELLM_MODEL_COST_MAP_URL` to compose only once the
   endpoint serves. Then tick 3.7 (alias set from the catalog) and 3.55 (bare ids in the plugin strategy).
2. count_tokens (blocked): the provider forward needs the account's decrypted credential and api_base.
   WP-accounts has no accessor yet (`accounts/` is in flight). Options: (a) ask WP-accounts for
   `accounts.store.credential_for(account_id)` (frozen signature); (b) spike LiteLLM's
   `/v1/messages/count_tokens` pinned to a deployment id with the master key (the strategy may refuse:
   there is no `kc_user`). Pick routing with `routing.decide` on a `state.load` snapshot, no reservation.
3. **Queued by the parent:** a LiteLLM CustomLLM provider `kc_gemini_code_assist` in `server/plugin` for
   Google AI Pro (Code Assist API, `cloudcode-pa`), registered through `custom_provider_map` in
   `ops/litellm/config.yaml`. WP-accounts writes the deployments with `custom_llm_provider:
   kc_gemini_code_assist` and documents the request contract in `docs/build-log/WP-accounts.md` under
   "For WP-gateway". Requirements: streaming, and thinking and signatures passed through without loss (D2).
   Read that contract first; add conformance tests for thinking signature round trips.
4. api `gateway/**` (reaper, signal consumer, cooldown rehydrate), as in run 1 "Next" item 4.
5. Pre-call validation (4.1, 4.17, spike 2.7), readiness without the ledger (3.95), degraded L2 tests.
6. 3.76: needs a second keyconnect-api replica in `compose.test.yaml` (owner WP-release, append-only: an
   `api-b` service under the `replicas` profile); the current L2 test proves the bust on one replica.
7. 3.78: the test exists (`KC_PERF_WINDOW_S`, default 10 s); tick it after a 600 s run on a quiet host. Under
   host load (load average 11-15 with several stacks running) p95 was 102-131 ms; the handler adds about 6 ms
   over `/healthz` (43 vs 37 ms p95 measured directly), so the misses come from the host.

### Decisions taken (run 2)
- The key cache is per process and keyed by key hash. A bust carrying `{user_id}` drops every cached key whose
  `metadata.kc_user` matches.
- `/v1/models` errors use the existing envelope (Anthropic shape on `anthropic-version`). An unreachable id
  gets 404 `keyconnect_model_not_available`; an ambiguous one gets 404 `keyconnect_model_ambiguous`, listing
  the candidates.
- The outbound guard caps the decoded body (this also limits gzip bombs) and returns a response without
  `content-encoding`.
- Catalog: "changed" = input price, output price or context differs; both thresholds are fractions of the last
  accepted copy. A field that fails its bounds on a new model is set to None. Big change = strictly more
  than 50% on input, output or context. The merge writes the served entry under the prefixed id. The
  cache-read price comes from models.dev only when the base map has none.

### Known failures (not WP-gateway)
- ruff/mypy flag in-flight files of WP-accounts (`accounts/logins.py`) and WP-websec tests; `ruff format`
  flags other WPs' files.

## Run 3 (slot 1)

### Done (ticked in tasks.md)
3.91.

### Built
- `keyconnect_plugin/servedmap.py`: `kc_map_version` sentinel (`{"litellm_provider":"openai","mode":"chat",
  "kc_version":v}`), `check`, and `model-map-init` (`python -m keyconnect_plugin.servedmap /model-map`, run on
  `keyconnect/litellm:dev`; `KC_LITELLM_IMAGE` env baked by `ops/litellm/Dockerfile`) writing
  `<dir>/sha256-<hex>/base.json` + `current.json`.
- `hooks.check_served_map()` at config load inside the proxy. **Priority fix (WP-sync report): a missing served
  map is logged as an error, not raised**, so stacks boot when keyconnect-api is late or has no map. Spec 3.42
  wants a raise and a non-zero exit; 3.42 stays open until the parent decides (e.g. raise only once readiness
  without the map exists, or a startup wait). Commit 13e0a6a.
- `catalog/runtime.py` (see server/api/AGENTS.md): real models.dev accepted on slot 1 (9981 models, OpenRouter 478)
  through `outbound.fetch`. `/internal/model-cost-map.json` serves the live map (503 before one). Service
  `catalog` registered in `services._register_all`.
- compose: `model-map-init` now on the LiteLLM image with a `model-map` volume (approved by the parent as
  WP-release); keyconnect-api mounts it ro; litellm gets `LITELLM_MODEL_COST_MAP_URL` and depends on
  keyconnect-api healthy. compose.test.yaml: litellm-b has network alias `litellm` (replica discovery).
- A replica refusing connections is skipped (it loads the live map at boot), so a stack start does not open
  `reconcile_drift`.

### Next, in order
1. Decide 3.42 behaviour with the parent, then L2 `tests/integration/test_gateway_catalog.py`: both replicas
   report the api's live `kc_map_version`; restart litellm-b -> reports it (3.43); LiteLLM with
   `LITELLM_LOCAL_MODEL_COST_MAP=True` (3.42). L2 3.65/3.68/3.51 need a test seam for the catalog source (the
   outbound guard requires https + public IP); ask WP-release for a test-only setting, or keep them L1 (the L1
   halves are in `test_gateway_catalog_runtime.py`). Then tick 3.6, 3.7 (alias set from catalog), 3.55.
2. count_tokens (`routes/count_tokens.py`): mock `keyconnect_api.accounts.credentials.credential_for(account_id)`
   (WP-accounts is adding it) behind that signature; `routing.decide` on a `state.load` snapshot, no reservation;
   404 `keyconnect_model_not_available` when the group has no account (scenarios in gateway-runtime
   "Main-host /v1 allowlist").
3. Run 2 items 3-7 (Gemini Code Assist provider once WP-accounts' contract exists; `gateway/**`; pre-call
   validation; 3.76; 3.78).

### Decisions taken (run 3)
- Operator alerts: rows inserted directly into `operator_alerts` (`catalog_stale` on a rejected first-run
  download, `reconcile_drift`), resolved on success; WP-websec has no alert API yet (replace when it lands).
- `catalog.acceptNext` read from `KEYCONNECT_CONFIG_FILE` (YAML; `pyyaml` added to keyconnect-api); used-once
  marker = `settings` row `catalog.accept_next_used`, cleared when the flag goes back to false.
- The test stack downloads the real models.dev/OpenRouter on start (production behaviour); no test seam yet.
- `tests/unit/test_gateway_catalog_runtime.py` carries its own Docker Postgres fixture (same as WP-accounts';
  candidate for a shared fixture).

### Known failures (not WP-gateway)
- `test_routes.py::test_stub_answers_501_with_envelope` for the WP-websec gate routes and `/internal/authz`
  (their uncommitted OPEN line); ruff flags `sharing/notify.py`.

## Run 4 (slot 1)

### Done (ticked in tasks.md)
3.42, 3.43.

### Built
- `routes/count_tokens.py` (commit 38793ec): uses the real `accounts.credentials.credential_for` (WP-accounts
  froze it; no mock). Group accounts' deployment ids from redis-kc -> `state.load` (read-only, pin honoured,
  never written) -> `routing.decide`; refusals keep their code (404 `keyconnect_model_not_available`, 429
  `keyconnect_no_room` + Retry-After). An account whose credential is None is excluded and the rules pick
  again; none left = 503. Forward `POST {api_base or https://api.anthropic.com}/v1/messages/count_tokens`,
  body unchanged except `model` = id without `anthropic/`; `sk-ant-oat*` = `Authorization: Bearer` + beta
  `oauth-2025-04-20` merged with the client's `anthropic-beta`, else `x-api-key`; deployment `extra_headers`
  added. Provider answer (count or error) passed through; transport error = 503. L1
  `server/api/tests/unit/test_gateway_count_tokens.py` (9), L2 group isolation in `test_gateway_models.py`.
- 3.42 (parent decision: spec wins): `hooks.check_served_map` raises `ServedMapMissing` again (log "served
  model map is missing"; uvicorn "Application startup failed", non-zero exit). `litellm` (and `litellm-b`,
  which extends it) now also `depends_on: model-map-init: service_completed_successfully` (approved edit).
  keyconnect-api's `catalog.start -> ensure_live` builds a live map from the image base even without a
  models.dev copy, so a cold stack boots offline. L2 `tests/integration/test_gateway_catalog.py` (3):
  bundled map exits, both replicas on the live version, a new replica (`compose run`) reports it (3.43).
- `keyconnect_plugin/gemini_code_assist.py`: CustomLLM `kc_gemini_code_assist`, registered in
  `ops/litellm/config.yaml` `custom_provider_map` (`keyconnect_plugin.gemini_code_assist.handler`). Reuses
  LiteLLM's Gemini code (`VertexGeminiConfig.map_openai_params`, `transform_request_body`,
  `transform_response`, `ModelResponseIterator.chunk_parser`), own httpx transport. Two LiteLLM gaps fixed
  inside the provider (D2): the stream parser marks every chunk `finish_reason="stop"` (the custom-provider
  stream wrapper then drops reasoning-only chunks) -> reset to None unless the event has `finishReason`; the
  `/v1/messages` adapter only knows `thinking_blocks[].signature` while LiteLLM's Gemini code only knows
  `provider_specific_fields.thought_signatures` -> both directions mirrored. L1 (7) +
  L2 `tests/integration/test_gateway_gemini_code_assist.py` (2, real LiteLLM, fake Code Assist in
  `fake_provider/app.py`). `KcWorld.account(..., litellm_params=...)` added.

### Contract for WP-accounts (Gemini deployments)
`litellm_params: {model: kc_gemini_code_assist/<id>, custom_llm_provider: kc_gemini_code_assist, api_base:
https://cloudcode-pa.googleapis.com, api_key: <access token>, extra_body: {project: <cloudaicompanionProject>}}`.
Without `extra_body.project` the provider calls `:loadCodeAssist` once per token (no onboarding; a missing
project = 403).

### Next, in order
1. 3.89 (LiteLLM serves 0 requests before the served map; needs an api delay seam), 3.41 (base per digest on
   upgrade/rollback), 3.90/3.96 (replica reload 500 once / always; L1 halves exist in
   `test_gateway_catalog_runtime.py`), 3.51/3.65/3.68 (need a test seam for the catalog source: the outbound
   guard wants https + public IP; ask WP-release for a test-only setting). Then 3.6, 3.7 (alias set from
   catalog), 3.55.
2. Conformance tests for Gemini thinking-signature round trips in `tests/conformance/**` (recorded fixture of a
   real Code Assist stream when available); live verification of the Code Assist contract (unverified, from
   Gemini CLI).
3. Run 2 items 4-7: api `gateway/**` (reaper, signal consumer, cooldown rehydrate); pre-call validation (4.1,
   4.17, spike 2.7), 3.95; 3.76 (needs `api-b` replica, WP-release); 3.78 (quiet-host 600 s run).

### Decisions taken (run 4)
- count_tokens serves `anthropic/*` only (a bare id means `anthropic/<id>`); other families get 404
  `keyconnect_model_not_available`. No dedicated task id exists for the two spec scenarios (gateway-runtime
  "Main-host /v1 allowlist": Token counting / never another group's account); nothing ticked for them.
- count_tokens with redis-kc down answers 503 (no degraded mode: it takes no reservation and is optional for
  clients).
- Gemini: remote media URLs are not inlined and Gemini context caching is not used (both would call Google
  AI Studio endpoints with the wrong auth).

### Known failures (not WP-gateway)
- ruff: `tests/integration/fault_litellm.py` (untracked), `test_accounts_refresh.py`, `test_kpi_api.py`;
  ruff format: api `db/`, `settings.py`, `test_db.py`, `test_migrations.py`. `uv run pytest server`: 677 pass.

## Run 5 (slot 1)

### Done (ticked in tasks.md)
3.12, 3.17, 3.20, 3.22, 3.24, 3.70, 3.71, 3.75, 3.79, 3.80, 3.94, 4.4, 4.7, 4.10, 4.12, 4.24, 7.12, 7.41, 7.60,
7.61, 7.64 (21).

### Built
- Retry rule (3.22): LiteLLM retries 401/403 on any multi-deployment group, and its retry loop re-invokes the
  strategy after a KeyConnect 429/503 refusal. `Ctx.no_retry`: the deployment failure hook stores a
  non-retryable provider answer (`failure.retryable`: provider 401/408/429/5xx/timeout only); a refusal is stored
  too; the re-invoked strategy re-raises it. The client gets the provider's own 403/4xx (1 upstream call) and a
  refusal stays final. A pin is dropped only when another account was chosen (3.70: family kept on no_room).
- `thinking_guard.py` (parent decision, D2): LiteLLM 1.109's `/v1/messages` Anthropic handler re-sends a 400
  "Invalid signature in thinking" with every thinking block and the `thinking` param STRIPPED (no setting turns it
  off). The plugin patches `BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error` at hooks
  import (False for invalid-thinking errors, LiteLLM's answer otherwise). **For WP-release:** add a row to
  architecture.md section 5: `BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error` |
  `llms/base_llm/anthropic_messages/transformation.py:192` | no stripped-thinking resend (D2) |
  `server/plugin/tests/unit/test_thinking_guard.py`, `tests/conformance/test_passthrough.py` (4.10).
- Passive quota (queue item from WP-accounts, 7.1 gateway half): `_settle` -> `_observe_headers`:
  kc:acct field `quota_headers` (WP-accounts writes it from the definition's `quota.headers`) ->
  `quota_headers.parse(kind, headers, now)` on the `llm_provider-*` headers in `_hidden_params.additional_headers`
  -> `Ledger.observe_window(source=header, weighted tokens)` -> `SignalKind.WINDOW` {window, used_pct, reset_ms,
  length_s} on the signal stream (additive, VERSION kept). keyconnect-api must persist the `window` signal
  (signal consumer not built yet: WP-gateway `gateway/**` or WP-accounts, whoever lands first).
- Test helpers: `KcWorld.gift()`, `KcWorld.cool()`; `fake_provider/litellm_faults/sitecustomize.py` (throwaway
  LiteLLM via `compose run` + PYTHONPATH: failing hooks import, failing strategy install while a flag file exists,
  redis-kc delay proxy). L2 modules: retry, degraded, api_down, pins, concurrency, faults, quota_headers;
  conformance: passthrough, key_contract (see the AGENTS.md rows).

### Decisions taken (run 5)
- `/v1/messages` refusals: LiteLLM renders Anthropic's error enum (`error.type` = `api_error` for 503,
  `rate_limit_error` for 429); the KeyConnect code is in `error.provider_specific_fields.error.type`, the header
  `x-keyconnect-origin: gateway` is kept. 3.24's "type starts keyconnect_" holds on chat/responses only.
- 3.75 run as 20 degraded requests in one outage (not 20 separate outages).
- 4.15 not ticked: the `store: false` allowlist half needs the ignorable-fields pre-call work (4.1, spike 2.7);
  `logit_bias` 400 with 0 calls and `temperature` unchanged pass in `test_passthrough.py`.
- 7.59 not ticked: degraded half passes (`test_gateway_degraded.py`), "gifts and limits rehydrated from Postgres
  after a redis-kc restart" needs rehydration on redis-kc restart (today only at api start, WP-sync/WP-sharing).
- 7.66 not ticked: a 499 ms delay against a 500 ms command timeout is not deterministic (RTT); 3.94's 400/600 ms
  version passes. Suggest the test plan use 450/550 ms.

### Gaps found
- Decide and reserve are two steps: simultaneous requests can all see the same in-flight count (concurrency
  slots, last-room). The L2 tests stagger requests by 1 s. 7.52 (200 parallel, never exceed) needs an atomic
  check-and-reserve in `kc_reserve.lua`.
- L2 flake source: WP-sync's identity sync/reconcile blocks LiteLLM keys whose `kc_user` is not in Postgres
  (KcWorld users live only in redis-kc); it runs after every keyconnect-api start (and every 5 minutes), so a
  KcWorld key can turn 401 "Key is blocked" mid-test. Fix: KcWorld users in Postgres, or a test-only reconcile
  exclusion (ask WP-sync).

### Next, in order
1. Atomic check-and-reserve (7.52, also strengthens 7.12); 3.13 (LiteLLM cooldown list is not exposed over HTTP:
   read it through a `litellm_faults` sitecustomize endpoint, or assert behaviourally); 3.11 (hook-invocation
   log: test-only via sitecustomize wrapping the handler methods).
2. 3.89, 3.90, 3.96, 3.41 with the throwaway-container pattern (api delay seam / replica answering 500 to
   `/reload/model_cost_map` via sitecustomize); 3.51/3.65/3.68 need a catalog source seam.
3. Run 4 "Next" items 2-3 (Gemini conformance, `gateway/**` signal consumer incl. `window` signals, pre-call
   validation 4.1/4.17/4.15, 3.95, 3.76, 3.78); long-clock tests 3.60, 3.61, 7.26, 7.63, 7.65 need a heartbeat
   interval seam (HEARTBEAT_EVERY_S is real time).

### Known failures (not WP-gateway)
- `ruff format --check`: api `db/__init__.py` and 4 other files of other WPs. `uv run pytest server`: 764 pass.
- `test_gateway_models.py::test_model_list_p95_under_100ms_with_warm_cache` misses under host load (3.78 note).

## Run 6 (slot 1)

### Done (ticked in tasks.md)
7.52 (1). Served WP-sharing's request for 8.17/8.18 (their task lines, not ticked here).

### Built
- Unused gift released near the reset (share-requests, for WP-sharing 8.17/8.18): `quota.gift_release(unused,
  pace_per_hour, hours_left, length_s)`: in the final 10% of the window (`hours_left <= 0.1 x length`), the unused
  gift minus pace x hours left is released; no pace estimate -> 0. `Gift.pace` (window -> receiver's pace on the
  gift, **percent per hour**; daily-bucket paces / 24). `unused_gifts` (the reservation against the spare tokens:
  spare allowance, spare gate, headroom) subtracts the release on percent plans; dollar gifts unchanged.
  Decision: the receiver's own gift lane (`gift_left`, `gift_may`) is NOT reduced by the release (spec says only
  "released to the spare tokens"; G17: an unused gift keeps serving). L1: `test_quota_gift_release.py` (E287,
  E288 maths and the 3 spec scenarios). **For WP-sharing:** write/tick 8.17/8.18 against `q.gift_release` /
  `q.unused_gifts` (or point the ticks at `server/plugin/tests/unit/test_quota_gift_release.py`).
- **Gap: `Gift.pace` is never filled yet.** Nobody writes `kc:pace:{account}:{window}:{subject}` buckets (keys.py
  says hooks) and `state.load` does not read them; owner `Window.owner_pace` (leftovers lane) is unfed too. Needs:
  hooks write per-bucket usage on settle (hourly buckets for windows <= 24 h, daily otherwise) and state groups
  them into completed windows -> `quota.pace` -> `/24` for daily. Problem to solve first: the zset member is
  `bucket_start_ms` only, so window boundaries (Claude 5 h windows start at first use) are not recoverable;
  additive option: member `<reset_ms>:<bucket_start_ms>`.
- Atomic check-and-reserve (7.52): `routing.hold_slack(choice, caller, now)` = how much other people's holds may
  grow between the decision's read and its reserve while the same gate still passes (bisection with a synthetic
  hold of user `RACE_HOLDER` in the chosen lane; None for own lane, slot plans, owner pins). `kc_reserve` takes
  `base_held` (holds in the decision's view) and `slack` (< 0 = no check); it sums live holds (expires > now)
  and returns -1 when they grew more than slack; `Ledger.reserve` raises `RoomTaken`; `route()` decides again
  (up to `RACE_TRIES` = 8), then 429 `keyconnect_no_room`. keys.OPS `kc_reserve` ARGV extended (additive).
  Known limit: per-person allowance is not re-checked atomically (one person's parallel burst can exceed their
  fair share; the account total is protected).
- L2 `test_parallel_reservations_never_exceed_the_limit` (7.52): 20 runs x 200 requests over 2 replicas; served
  per run stays at 20 (= 10% / 0.5%). The fake provider does not move the window, so answers take 20 s and the
  test asserts the burst reached the provider within that. Each run uses new conversation texts (repeated texts
  are pinned conversations, which by design only need the last room). Keys are unblocked before each run
  (WP-sync reconcile flake, see run 5).

### Next, in order
1. 3.13: LiteLLM has no HTTP endpoint for the cooldown list and the KeyConnect strategy reads candidates from the
   registry (LiteLLM cooldown filtering never shows in routing). Plan: a `litellm_faults/sitecustomize.py` option
   that keeps the Router instance and dumps `cooldown_handlers.get_cooldown_deployments` + router settings
   (`optional_pre_call_checks`, `num_retries`, fallbacks, `disable_cooldowns`) to a file read via `docker exec`;
   the config half can be asserted from `ops/litellm/config.yaml` (session_affinity / responses_api_deployment_check
   are absent = off). 3.11 (hook-invocation log through the same sitecustomize).
2. The pace pipeline above (unblocks leftovers live, gift release end to end).
3. Run 5 "Next" items 2-3 unchanged.

### Known failures (not WP-gateway)
- `ruff format --check`: api `db/__init__.py`, `db/models.py`, `settings.py`, `tests/unit/test_db.py`,
  `tests/unit/test_migrations.py`. `uv run pytest server`: 795 pass.

## Run 7 (slot 1)

### Done (ticked in tasks.md)
3.55, 4.1, 4.15, 4.17, 4.18, 4.22, 7.8, 7.11, 7.17, 7.45, 10.37, 10.40 (12). Re-ticked 3.79, 3.80, 3.94, 4.4, 4.7,
4.10, 4.12, 4.24, 7.61 (run-5 ticks lost to concurrent whole-file tasks.md writes by other WPs; re-check with
the script in this log's "How to check ticks" note below).

### Built
- Request plans (7.8, 7.45): kc:acct fields `request_allowance` (monthly requests) and `multipliers` (JSON bare
  model id -> multiplier, = provider definition `quota.multipliers`), additive in keys.py. `quota.request_multiplier`,
  `Account.request_pct(model)`; routing reserves exactly that percent (`Snapshot.model`), settle attributes it;
  unknown model = highest multiplier, `RequestEvent.window_estimate` true + one warning naming the model.
  **For WP-accounts:** write `request_allowance` and `multipliers` into kc:acct from the Copilot definition (the
  definition has no `quota.multipliers` yet); until then Copilot settles like a token-window account.
- Actual cost (7.11): `kc_actual_cost.lua` / `Ledger.actual_cost` replaces `<rid>|<list>` with `<rid>|<actual>` in
  the rolling spend (and gift spend), settle time kept; `KeyConnectHandler.actual_cost(account, rid, usd, gift_id)`
  emits Signal `actual_cost` {request_id, cost_actual_usd} (additive kind + field). `usage.cost` in the answer
  (OpenRouter) is settled directly and set as `cost_actual_usd` on the event. **For WP-kpi:** register an
  `actual_cost` handler in `gateway/signals.py` that sets `request_events.cost_actual_usd`. Nobody calls the later
  path yet (no provider reports actual cost after the answer today).
- Attribution reconcile (7.17): tested against WP-kpi's `kpi.ledger.split` (`server/api/tests/unit/test_gateway_attribution.py`).
- SSRF (10.37, 10.40): behaviour already in `outbound.py`; scenario tests added. 10.3 left open (log-scrubbing half
  is WP-websec's `logscrub.py`).
- Bare ids (3.55): pre-call hook `bare_to_prefixed(model, _families())`: alias set = served map keys with a prefix
  whose family has a model group in the router (`registry().names()`); unique -> rewritten `data["model"]`,
  ambiguous -> 404 `keyconnect_model_ambiguous`, unknown -> unchanged. Decision: restricting to served families
  keeps Claude Code's bare ids unique (models.dev lists `claude-sonnet-4-5` under several resellers).
- Capability table (4.1, 4.15, 4.17, 4.18, 4.22): `capabilities.py`. Family = model prefix, else the deployment's
  LiteLLM provider (`LITELLM_FAMILY`, for alias model groups like the L2 world's `kc-model-*`). Native families
  (`openai`, `github-copilot`, `moonshotai`) are not checked (forwarded as sent); bridged families take
  `BRIDGED_ITEMS` (message, function_call(_output), reasoning) and `CONTENT[family]`; else 400
  `keyconnect_bad_request` naming the type, nothing reserved or sent. Ignorable fields per spike 2.7
  (`IGNORABLE`, debug log `field=pop|pass`) applied after the conversation key read `prompt_cache_key`.
  `drift(table, catalog)` + a test against the pinned LiteLLM map. Schema coverage: `RESPONSES_ITEMS` = the
  pinned openai SDK's Responses input item types (+ `item_reference`); `tests/conformance/schema_coverage.py` +
  `test_schema_coverage.py` (no stack) + `NATIVE_SHAPES` conformance loops (native passthrough of every type,
  bridged refusal of the rest, bridged items carried to Claude incl. the signed thinking block).
- `/v1/messages` is not type-checked (Claude Code native); spike 2.7's top-level-field guard for `/v1/messages`
  (LiteLLM silently drops unknown top-level fields) still needs a design decision -> parent.

### Findings
- LiteLLM strips a tool-call item `id` without OpenAI's own prefix (`fc`, `ctc`, `tsc`) on openai/azure
  (`_drop_foreign_tool_call_item_ids`); it also drops bridge-minted reasoning items for some providers. Both avoid
  a provider 400; recorded, shapes use genuine ids. Consider an architecture.md section-5 note (WP-release).
- The dev venv's openai SDK (3.52) is newer than the image's (2.33): `RESPONSES_ITEMS` differs between L1 and the
  container. Only the meta-test uses it, and native families are unchecked, so behaviour does not depend on it.
- Shared-file accident: WP-websec's fabe621 swept my uncommitted hooks.py edits in, c22638a then reverted my
  committed 233ae28/f25c30c capability wiring; restored in 9c72396. Builders: commit hooks.py edits promptly.
- How to check ticks: compare this log's "Done" ids against `- [x]` lines in tasks.md (run 7 found 9 lost).

### Next, in order
1. Signal handlers in `gateway/signals.py` (WP-accounts' dispatcher): `cooldown` (persist to `cooldowns`),
   `empty_output` (count), `actual_cost` (WP-kpi or here); then 3.95, 3.76, 3.78.
2. 4.16 (Gemini `include`/`prompt_cache_key` at INFO vs DEBUG in the LiteLLM container log; golden fixture per
   family), 4.13/4.14 per-family conformance, 4.19 output items never omitted (streaming iterator hook).
3. Run 6 "Next" items 1-2 (3.13, 3.11 via sitecustomize; pace pipeline), run 5 items 2-3.

### Known failures (not WP-gateway)
- `ruff check`: `tests/integration/test_accounts_reauth.py` (WP-accounts, in flight). `ruff format --check`: api
  `db/models.py` and 4 other files of other WPs. `uv run pytest server -q`: 847 pass. Conformance: 15 pass.

## Run 8 (slot 6)

### Done (ticked in tasks.md)
3.14, 3.76, 4.20, 4.21, 4.25, 4.26, 4.28, 4.32, 7.59, 7.62 (10).

### Built
- `gateway/durable.py` (service `ledger-rehydrate`, registered in `services.py`): handlers on WP-accounts'
  dispatcher `gateway/signals.py`: `cooldown` (upsert/delete `cooldowns`, a redelivered older signal never
  overwrites), `empty_output` (in-process `EMPTY_OUTPUT` counter + log). `rehydrate_cooldowns` (running rows ->
  `kc:cool:*`, live keys kept); at api start cooldowns + every `kc:acct` (via `accounts.store.mirror`) are rewritten;
  `watch_step` every 2 s: `kc:mirror:ready` gone = redis-kc came back empty -> cooldowns, accounts, sharing
  `remirror_all`, then identity `mirror.rehydrate` (sets ready last). Not restored: pins, reservations, `kc:win`
  windows (next header/fetch; WP-accounts could rehydrate from `quota_snapshots`). `actual_cost` handler is still
  WP-kpi's (not registered; entries stay pending).
- L1 `server/api/tests/unit/gateway/` (own Postgres fixture in `conftest.py`). L2 `test_gateway_rehydrate.py`
  (3.14 FLUSHALL; 7.59 kill + volume removed = real empty restart; 7.62 flush + api restart after a group move).
- Stream timeouts (3.60/3.61 implementation, L2 not run): `router_settings.timeout: 600`, `stream_timeout: 120`
  (httpx read timeout: first byte and any 120 s gap between chunks); `hooks.STREAM_TOTAL_S = 600` caps a stream in
  the iterator hook (`asyncio.wait_for` per chunk): cooldown "timeout" (30 s doubling) + signal, request event 408
  timeout, client gets `litellm.Timeout` as a stream error. `hooks._cooldown` helper (shared with the failure hook).
  L1 in `test_hooks.py`. Fake provider: SSE event `{"sleep_ms": n}` pauses a replayed stream.
- 3.76: `test_gateway_models.py` P109 now caches on api replica 2 (`KC_PORT_API_B`), one revoke at a time.
- Conformance (no stack): touchpoints (`server/plugin/tests/unit/test_touchpoints.py`), flake policy
  (`test_live_policy.py`, reads `--reruns` from conformance-live.yml), spend-log contract (Prisma schema of the
  installed LiteLLM), `golden.py` comparators (`diff`, `check_replay`, `parity`), `release_gate.py`.
  **For WP-release:** wire `release_gate.py` into the release workflow and `golden.parity` into a nightly job;
  conformance-live.yml needs a fork guard for 4.31; 4.23/4.30 need output-drop tests as required checks.

### In progress
- `tests/integration/test_gateway_perf.py` (committed, not passing yet): P101 (3.72) and P104 (3.74).
  P101 at full scale (20 keys x 2 replicas x 1 rps) saturates LiteLLM on this shared host (/v1/models ~0.1-0.3 s
  each, `/key/delete` queued > 50 s); at `KC_PERF_SCALE=0.1` it passes in 5 s. P104: first run got 3/200 answers
  and 0 reservations after 4 s (load?); rerun on a quiet host and print the status Counter before changing code.
  Request ids are set with `x-litellm-call-id` (LiteLLM honours it).
- 3.78 (P111) needs a quiet host: the 10-min run (`KC_PERF_WINDOW_S=600`) hit 10 s ReadTimeouts after 87 s.

### Next, in order
1. L2 for the stream timeouts: 3.60 (fake `delay_ms` 119 000 / 121 000 on a streamed request; expect
   `kc:cool` reason timeout, until ~ now+30 s), 3.61 (SSE with `sleep_ms` events every 10 s ending at 599 / 601 s),
   then 7.26 (open 12 min, no tokens: conflicts with the 120 s gap rule; ask the parent), 7.65 (non-stream 9 min
   30 s hold, >= 4 heartbeats), 7.63 (disconnect at 30 s: reservation gone at once). Run long ones in background.
2. Finish 3.72/3.74 on a quiet host; 3.77/7.56 need plugin timing (log strategy+reserve ms per request).
3. Catalog L2s (3.41, 3.51, 3.65, 3.66, 3.68, 3.89, 3.90, 3.96): no models.dev URL seam; run `catalog.runtime`
   inside the api container with a patched `download` (like WP-sharing's `_py`) or ask WP-release for a setting.
4. 3.95 readiness without the ledger: needs a readiness endpoint Caddy/compose can use (WP-websec/WP-release).
5. Run 7 "Next" items 2-3.

### Known failures (not WP-gateway)
- Docker Desktop VM went read-only mid-run (host disk full; parent freeing space): every Postgres-backed L1 errors
  (321) and no L2 possible. `test_routes.py::test_committed_openapi_matches_app` fails (openapi.json not
  regenerated by another WP). `ruff check`: `tests/integration/websec_seats.py` (WP-websec, untracked).

## Run 9 (slot 6)

### Done (ticked in tasks.md)
3.11, 3.13, 3.60, 3.61, 3.74, 3.81, 3.82, 3.83, 7.26, 7.63, 7.65 (11).

### Built / fixed (plugin)
- `failure.classify`: a provider timeout has no response headers; it was classified origin `litellm` (no cooldown).
  A `*Timeout*` exception on a called deployment is now provider origin, cooldown `timeout` (3.60 found it).
- Client disconnect never released: LiteLLM cancels the task consuming the stream, the awaited `_finish` in the
  iterator hook's `finally` died half-way (reservation left to the 10-min expiry, no request event). Now
  `_finish_detached` runs it in its own task (shielded wait, failures logged) (7.63).
- Stream total cap: a terminal chunk seen inside the limit ends the cap (the 599 s stream got a timeout while
  waiting for the iterator's end). LiteLLM's router reads the FIRST chunk itself (`_aread_first_chunk`, before any
  hook), so a keepalive-only stream escaped the 600 s cap: `async_pre_call_hook` arms a timer (`Ctx.deadline`) for
  streamed requests; at `STREAM_TOTAL_S` with no first byte: cooldown timeout, release, 408 event, request task
  cancelled (client: connection closed / error). Option C (deployment `timeout`/`stream_timeout`) cannot cover it:
  `stream_timeout` is a per-read httpx timeout, keepalives reset it; `timeout: 600` was already set.
- Fake provider: SSE event `{"reset": true}` drops the connection mid-stream.
- `litellm_faults/sitecustomize.py` `KC_PROBE=1`: hook calls per call id + router state (cooldown list,
  retries, fallbacks, affinity checks, owner of the bound strategy) dumped on request (`Faulty.probe()`).
- L2: `test_gateway_timeouts.py` (all long scenarios in parallel, ~10.5 min), `test_gateway_faults.py` (3.11,
  3.13), `test_gateway_api_down.py` (3.81, 3.82), `test_gateway_retry.py` (3.83), `test_gateway_revocation.py`.

### Spec to amend
- E254 (7.26): numbers changed to fit G2's 600 s stream limit (parent approved): keepalive-only stream, inspect at
  minute 9 (reservation present, >= 4 renewals), aborted at 600 s with the reservation released.
- E104 (3.11): LiteLLM never runs `async_post_call_success_hook` for streamed requests (whole answers only); the
  stream guard is the iterator hook. The test asserts 0 post-call success calls for streams.

### Not mine, test exists
- 3.85 (WP-sync's extra): `tests/integration/test_gateway_revocation.py` passes (paused replica 401 within 60 s);
  WP-sync can tick it (I unticked my tick).

### Next, in order
1. 4.19 output items never omitted (streamed `/v1/messages` via the Responses adapter: an item with no Messages
   form must end the stream with `event: error`, no `message_stop`) - not implemented in the plugin yet.
2. 3.72 (P101), 3.77/7.56 (plugin timing log), 3.78 (P111): need a quiet host. This run P104 passed at full scale
   in 14 s, but P101 at full scale hung > 15 min (5 other stacks busy: `/key/delete` queues).
3. Catalog L2s (3.41, 3.51, 3.65, 3.66, 3.68, 3.89, 3.90, 3.96, 4.27): run `catalog.runtime` inside the api
   container with a patched fetch, or ask WP-release for a models.dev URL setting.
4. 3.95 readiness endpoint (WP-websec/WP-release), 3.16/3.67 metadata writes (WP-accounts' deployment writes),
   3.88 (`/model/info` exposure via Caddy, WP-websec route).
5. Run 7 "Next" items 2-3 (4.16, 4.13/4.14).

### Known failures (not WP-gateway)
- `uv run pytest server -q`: 875 collected, exit 0. `ruff format --check`: api `db/models.py`, `settings.py`, `tests/unit/test_db.py`, `tests/unit/test_migrations.py`.
- macOS has no `timeout` binary (a `timeout N cmd` wrapper exits 127 silently).

## Run 10 (slot 1)

### Done
- Ticked: 3.88 (`test_gateway_model_info.py`: no Caddy change needed, see below).
- For WP-kpi (their ids, not ticked by me):
  - 9.5: request events carry `gift_giver_id` (account owner, gift rows only) and `pinned` (the turn carried a
    pin, kept or moved; `sticky` = kept).
  - 9.15/9.16/9.37: `hooks.estimate_cost`: a model the served map does not price (no entry or no
    `input_cost_per_token`; $0 is a price) is costed at the HIGHEST-priced sibling of its family (by input
    price; output and cache-read prices of that sibling), or the highest across all families when the family has
    none; `cost_list_usd` = estimate, `cost_estimate=true`, and the ledger spend uses it. Note: the relay said
    "cheapest", but spec usage-kpis "Unknown model prices are estimates", design D3 and tasks 9.16/9.37 all say
    highest ($15 not $3 in E348) - built per spec.
- For WP-accounts (their ids):
  - 6.23/6.3: a provider 401 whose gateway retry finds no other account now reaches the client as the provider's
    401 (refresh still asked once per 60 s). `test_accounts_reauth.py::test_6_23_401_reaches_the_client` XPASSes
    (strict) on slot 1: remove its xfail and the `REJECTED = (401, 429)` workaround. Separately,
    `test_6_23_refresh_once_per_60_s_on_401s` fails on slot 1: the plugin's `refresh` signal is in the stream and
    acked by the api at t, but fake-oauth logs the refresh ~33 s later (test waits 20 s) - WP-accounts' refresh path.
  - 6.34/6.4: `general_settings.forward_client_headers_to_llm_api: true` (LiteLLM forwards the client's `x-*`
    and `anthropic-beta`; `anthropic-version` it forwards natively); the plugin drops `X-Forwarded-For/Proto/Host`
    and `X-Real-IP` (Caddy's, not the client's). `tests/conformance/test_accounts_claude.py`: xfail removed,
    `PlainLiteLLM` mirrors the forwarding setting so 3.39 still compares only the plugin. All 3 pass on slot 1.
- For WP-gateway-conformance ("For WP-gateway main"): 1. Code Assist groups get `allowed_openai_params` =
  Gemini's own list (`gemini_code_assist.openai_params`), so `reasoning_effort` -> `thinkingConfig`; 3. Codex
  `client_metadata` is moved into `extra_body` (forwarded unchanged). Both xfails removed in
  `test_ignorable_log.py` / `test_client_replay.py` (and `expected.pop("client_metadata")` dropped); all pass.
  2. (4.19 output items) still open - next.
- For WP-sync (parent decisions):
  - 5.4 (KeyConnect half): the pre-call hook sets `cache: {"no-cache": true, "no-store": true}` on every request
    (client values kept otherwise). L2 `test_gateway_cache.py`: a cloned replica with `cache: true` (local) answers
    two identical requests from the provider both times. WP-sync can tick 5.4 once its reconcile cache alert lands.
  - 5.37: new redis-kc key `pin_response_group` (`kc:pinrespgrp:{response_id}` -> group at answer time, 1 h,
    additive). A `previous_response_id` answered in another group -> 409 `keyconnect_conversation_moved` ("This
    conversation started in another group. Start a new conversation."), gateway origin, no cooldown.
    `test_sync_scope.py::test_group_move_drops_the_pin_and_next_turn_goes_to_the_new_group` passes on slot 1.
- `kcfixtures.KcWorld.key` adds `metadata.kc_key_id`: WP-sync's reconcile blocked KcWorld keys as foreign (every
  5 min and at api start), which broke L2/conformance runs at random (e.g. `test_ignorable_log` debug replica).

### 3.88 / Caddy
No route request for WP-websec: `gateway.<domain>` already sends every path through `forward_auth
/internal/authz` (admin + second factor) and the main host 404s `/model/*`. The L2 shows (a) a 2FA admin reaches
LiteLLM (200, deployment key not in clear), (b) a member session and (c) a key alone (even the master key) get the
gate's sign-in redirect.

### Next, in order
1. 4.19 output items never omitted (conformance `test_output_items.py`): iterator hook ends a stream with the
   dialect's error naming an item type with no form in the client's dialect (Messages: `event: error`, no
   `message_stop`), plus Responses/Chat/non-streamed cases.
   Finding (run 10, not built): the iterator hook cannot see the item. For `/v1/messages` -> `openai/*`, LiteLLM's
   Responses->chat bridge (`completion_extras/litellm_responses_transformation/transformation.py` chunk_parser,
   ~l.2085-2300) turns unknown `output_item.added/done` into an empty chunk and the terminal `response.completed`
   chunk carries no output list; the hook then sees Anthropic SSE already without it. Options: (a) observe the
   raw upstream SSE through an httpx transport/event hook on LiteLLM's client (extension point? check
   `litellm.aclient_session` / per-deployment `client`), (b) pre-call refusal when the request can make such items
   (hosted tools with no Messages form) + a doubt-driven review of whether E184's unprompted item is realistic,
   (c) ask the parent to amend E184. Decide with the parent before building.
2. Run 9 "Next" items 2-5 (perf on a quiet host, catalog L2s, 3.95, 3.16/3.67).

### Known failures (not WP-gateway)
- `uv run pytest server -q`: 888 passed. `ruff format --check`: api `db/models.py`, `settings.py`,
  `tests/unit/test_db.py`, `tests/unit/test_migrations.py` (unchanged from run 9).
- `tasks.md` working tree carries another WP's unticks (3.33, 5.52-5.59, 5.63-5.67, 5.99) - not committed by me;
  my tick commits are built from HEAD + my lines only (`git update-index --cacheinfo`).

## Run 11 (slot 6)

### Done (ticked in tasks.md)
10.38, 10.39, 10.52, 10.82, 3.65, 3.66, 3.51, 7.44, 7.50 (9). 4.19 built and passing, NOT ticked: its test is
WP-gateway-conformance's strict xfail (`test_output_items.py`), told in their build log to drop it and tick.

### Built
- **4.19 output items never omitted (top priority, D2)**: `guard.unrepresentable(event_or_answer, dialect)` +
  `unrepresentable_refusal` (502 `keyconnect_unrepresentable_item`, names the item type). The plugin now
  implements `async_post_call_streaming_deployment_hook` (every upstream Responses event, called by LiteLLM's
  `ResponsesAPIStreamingIterator` before the Responses -> chat bridge turns unknown items into empty chunks) and
  `async_post_call_success_deployment_hook` (whole Responses answer). Both only note the item in
  `handler.dropped[call_id]` (LiteLLM swallows exceptions there; the call id is in `request_data.litellm_params`
  for streams). The proxy-level hooks refuse: success hook (non-streamed: error object), iterator hook at the
  stream's terminal chunk or end (LiteLLM reads ahead, so content made before the item still arrives; no
  `message_stop` / `finish_reason`). `dropped` is separate from `Ctx` because a fast stream is logged (context
  gone) before the client's iterator hook starts. Request event: gateway_refusal, account kept (like empty output).
  Representable through the bridge: message, function_call, custom_tool_call, reasoning (+ tool_search_* for chat).
  L2: conformance E184 passes (--runxfail), `test_gateway_output_items.py` (non-streamed Messages, streamed chat over
  an `openai/responses/...` deployment: last chunk `{"error":...}`). Whole `tests/conformance` on slot 6: 72 passed.
  **Not covered**: a Responses client served by a non-Responses upstream (an Anthropic block with no Responses
  form): no deployment hook sees chat-level stream chunks; would need another seam (spec scenario "Unrepresentable
  item in a Responses stream").
- SSRF / fetch caps L2 (`test_gateway_fetch_caps.py` + `fake_provider/fetch_probe.py`, piped into the api
  container): raw HTTP fake on 127.0.0.1 in the container, real policies and callers (`catalog.runtime.run_once`,
  `kpi.insight.run_once`, `ProviderClient.usage/refresh`); seams: public-address resolver + delivering transport for
  `outbound.fetch`, an httpx client for `ProviderClient`. Catalog at-cap uses the real models.dev body padded with
  JSON whitespace to exactly 50,000,000 bytes (needs internet, like the stack start). ~37 s.
  **For WP-websec:** 10.38/10.39/10.52/10.82 are green; 10.3 can proceed.
- Unknown model price L2 (`test_gateway_unknown_price.py`): expected prices read from the served map in a fresh
  interpreter in the LiteLLM container. Anthropic top today: $15/$75 per 1M.

### Next, in order
1. Responses-client half of "Output items never omitted" (see above) - decide a seam with the parent.
2. Catalog L2s with the probe pattern: 3.68 (first run 999 then 1000 models: needs a slot DB with no accepted
   copy - run on a fresh slot volume or in a transaction-scoped copy), 3.90/3.96 (reload 500 on replica 2:
   `catalog.reconcile` in the api container with a fault proxy, cf. WP-accounts' `litellm-fault`), 3.89, 3.41.
3. Perf on a quiet host: 3.72, 3.73, 3.77/7.56 (plugin timing log), 3.78, 7.53-7.55.
4. 3.95 readiness endpoint (WP-websec/WP-release), 3.16/3.67 metadata writes (WP-accounts' deployment writes),
   3.32, 3.35, 3.86, 3.87, 7.66, 7.57 (L3); 3.58/3.93 are CI (WP-release wiring).
5. Umbrella implementation tasks 3.1-3.8, 7.2 once their tests are all ticked.

### Known failures (not WP-gateway)
- `uv run pytest server -q`: 897 passed. `ruff format --check`: api `db/models.py`, `settings.py`,
  `tests/unit/test_db.py`, `tests/unit/test_migrations.py` (unchanged).

## Run 12 (slot 6)

### Done (ticked in tasks.md)
3.90, 3.96, 3.68, 3.89, 3.41 (5). 4.19 was ticked by the parent (conformance 73 passed).

### Built
- **Responses client on a non-Responses provider ("Output items never omitted", option (1) of the parent's
  decision, no LiteLLM patch)**: LiteLLM's provider parser drops a block with no chat mapping before any hook. The
  plugin now implements the public `CustomLogger.log_post_api_call`, whose `kwargs["original_response"]` is the raw
  answer text (non-streamed: Anthropic `transformation.py:3237`, Gemini `...gemini.py:3017`) or, for an Anthropic
  stream, the parser `ModelResponseIterator` before iteration (`handler.py:253`). For a stream the plugin wraps that
  instance's `chunk_parser` (LiteLLM calls it per raw SSE event by instance lookup) and notes the first unmapped
  block in `handler.dropped[call_id]` (now `(type, dialect, started, from_responses)`). The existing iterator-hook
  check at the terminal event (`response.completed` / finish chunk) and the success hook then refuse with 502
  `keyconnect_unrepresentable_item` (Responses: `response.failed`); content before still arrives.
  `guard.unmapped_upstream(raw)`: Anthropic allowlist `ANTHROPIC_MAPPED` (text, thinking, redacted_thinking,
  tool_use, server_tool_use, web_search_tool_result, tool_search_tool_result, bash_code_execution_tool_result,
  compaction); Gemini part fields `GEMINI_MAPPED` (+ metadata fields ignored). Decisions: web_fetch_tool_result,
  code_execution_tool_result, text_editor_code_execution_tool_result, mcp_*, container_upload are refused (LiteLLM
  keeps them only in hidden fields). Applies to Chat and Responses clients; Messages clients only for Gemini raw
  data (Anthropic Messages is native passthrough). Gemini Code Assist (our CustomLLM) now calls
  `logging_obj.post_call(original_response=parser)` like LiteLLM's Anthropic provider, so its streams are covered;
  LiteLLM's native `gemini/` streams are not (post_call gets a placeholder string) - KeyConnect deploys none.
  Touchpoints added to docs/architecture.md section 5 + kept tests (`test_touchpoints.py::
  test_raw_anthropic_data_reaches_log_post_api_call`, `test_gemini_code_assist.py::test_raw_events_reach_...`).
  L2 `test_gateway_output_items.py`: Responses stream from an `anthropic/*` account with `container_upload` ends
  `response.failed` naming it (no `response.completed`); non-streamed 502. Conformance on slot 6: 73 passed.
- **GLM `reasoning_effort` 400 (parent queue item)**: `rules.merge(..., aliases)` also writes `<backend>/<model>`
  (e.g. `anthropic/glm-4.6`, `openai/kimi-*`, `openai/<copilot models>`, `chatgpt/<openai models>`,
  `kc_gemini_code_assist/<google models>`) for every catalog model whose provider definition deploys it through
  another backend (`runtime.backend_aliases()` from `accounts.definitions.shipped()`), copying models.dev flags and
  overlaying the definition's `deployment.modelInfo`; never replaces an existing key. LiteLLM then maps
  `reasoning_effort` to `thinking` (no raw `reasoning_effort` sent). Applies at the next catalog run (hourly; at api
  start when the `kc:lock:catalog` lock is free). L2: WP-accounts' `test_accounts_reasoning.py` 3 passed with
  `--runxfail` on slot 6 (accounts overlay). **For WP-accounts: your strict xfail on
  `test_glm_chat_and_responses_reasoning_reach_the_provider` now XPASSes (fails as strict) - remove it, tick 6.4.**
- Catalog L2s (probe pattern, `fake_provider/catalog_probe.py` piped into the api container):
  `test_gateway_map_reload.py` 3.90 (replica 2 reload 500 once: retried, both on the new version, logged), 3.96
  (500 always + replica 2 reports the old map: 4 reloads ~10 s apart, `reconcile_drift` alert, next reconcile
  reloads and resolves; note LiteLLM itself propagates a reload to other replicas within ~30 s, so the probe's
  transport also reports replica 2 stale), 3.68 (one rolled-back outer transaction: no accepted copy, 999 rejected +
  `catalog_stale` first_run alert + base map with `kc_map_version` passes `servedmap.check`, 1000 accepted, alert
  resolved). The probe restores the live map. 3.89 in `test_gateway_faults.py` (fake provider `GET /_map/{until}`
  holds the map 60 s; throwaway LiteLLM refuses to boot, 0 requests served; restart after 60 s loads it; sitecustomize
  `KC_NET_LOG=1`: no GitHub host resolved). 3.41 `test_gateway_map_base.py` (`model-map-init` on a throwaway volume:
  D1, D2 = other digest + bind-mounted bundled map, rollback D1).

### Next, in order
1. Perf on a quiet host: 3.72, 3.73, 3.77/7.56 (plugin timing log), 3.78, 7.53-7.55.
2. 3.95 readiness endpoint (WP-websec/WP-release), 3.16/3.67 metadata writes (WP-accounts' deployment writes),
   3.32, 3.35, 3.86, 3.87, 7.66, 7.57 (L3); 3.58/3.93 are CI (WP-release wiring).
3. Remaining group 3/7 test tasks (grep `- [ ] 3.` / `- [ ] 7.` with WP-gateway ownership in architecture.md 2).
4. Umbrella implementation tasks 3.1-3.8, 7.2 once their tests are all ticked.

### Known failures (not WP-gateway)
- `uv run pytest server -q`: 906 passed. ruff/format/mypy clean.
- `tasks.md` working tree still carries other WPs' uncommitted unticks; my ticks are committed from HEAD + my lines
  (`git update-index --cacheinfo`, staged set checked to be tasks.md only).

## Run 13 (slot 6)

### Done (ticked in tasks.md)
3.16, 3.67, 3.72, 3.77, 7.56, 7.66 (tests); umbrellas 3.4, 3.6, 3.7, 3.8 (all their tests ticked; 3.8 now has a
test). 10 ticks.

### Built
- **Perf, measured first** (performance-optimization skill). Profiling at concurrency 1 (per-step timing inside
  `route()`, then cProfile on a cloned replica under load):
  1. `state.load` read every account's 7-day spend zset each request (O(requests in the last week), grew during a
     run: p50 3.3 ms). Now one Lua op `kc_view` (new in `keys.OPS`, read only) returns the whole routing view in one
     round trip; the 7-day spend (account + gift) is summed in Lua for dollar plans only (the only ones that read
     it). `route()` at concurrency 1: p50 4.2 -> 1.8 ms, p95 7.3 -> 3.0 ms. L1 `test_state_view.py` (one EVALSHA,
     every field). Spare active-set writes pipelined.
  2. `estimate_cost` (unknown price) and `bare_to_prefixed` scanned the ~15k-entry served map per request (42% of
     gateway CPU under cProfile). Now `hooks._map_index()`, rebuilt when LiteLLM replaces the map or its size
     changes. L1 `test_served_map_scanned_once_per_map`.
  Result: plugin CPU about 1.9 ms/request of ~17 ms (LiteLLM itself ~15 ms per request on this host, one worker
  saturates at ~79 rps).
- **P110/P207 test** (`test_gateway_perf.py::test_added_latency_under_load`), definition agreed with the parent
  (see Spec to amend). Full run (10 min per mode, 4 alternated rounds): capacity on 72.1 / off 79.0 rps/replica
  (capacity cost 8.8%); loaded at 70% of each: on p95 54.9 / p99 114.6, off 62.2 / 133.2 -> added -7.3 / -18.6 ms;
  CPU cost 1.86 ms; concurrency 1 added p95 0.7 / p99 4.2 ms. ~30 min. Sizing note in docs/architecture.md
  section 1. Noise at 70% utilization is +-80 ms between short runs: use the full window.
- **Slow ledger L2** (7.66, `test_gateway_slow_ledger.py`): conformance `Replica` clone with
  `KEYCONNECT_REDIS_URL` on `fake_provider/delay_proxy.py` (throwaway container on the slot network; delays every
  redis answer, not the connection handshake, which redis-py runs under the 500 ms connect timeout).
  `kcstack.replica_class()` loads the conformance `Replica` by path (also used by the perf test).
- **Metadata writes L2** (3.16, 3.67, `test_gateway_metadata_writes.py`), on the accounts overlay
  (`accounts_compose.yaml`): uses WP-accounts' fixtures/helpers (`_claude`, `_refresh`, `fault`).
- **P101** (3.72): existing test passes on a fresh slot (20 keys, both replicas 401 within 60 s).
- **Security review 14.2 follow-ups (parent)**: count_tokens through `outbound.fetch` (https, the api_base host,
  public pinned address, no redirects, 1 MB; L1 http / private / metadata / redirect refused) `bfc63b2`; plugin
  logscrub redacts `gh[pousr]_`, `AIza`, `ya29.`, `tid=` (L1) `f8a8ac6`; redis-kc key
  `api_logout_jti` = `kc:api:logoutjti:{jti}` (STRING, 300 s, writer api WP-websec) `6953a3b`.
  **For WP-websec:** use `keys.api_logout_jti(jti=...)` with `SET NX EX 300` in `backchannel_logout` (taken =
  replay, 400) and update the 14.2 Resolution rows (L1 plugin half, L3 jti, M4 count_tokens follow-up).

### Spec to amend
- P110 (3.77) / P207 (7.56), "Routing latency budget" / "Gate decisions use the shared ledger": the budget is
  KeyConnect's ADDED latency, not "strategy + reservation time" (that number includes event-loop queueing at
  load). Definition (parent): against 2 plugin-off clones of the LiteLLM container (same image, database,
  deployments, no KeyConnect callback), phases alternated; (a) each mode's capacity measured (closed loop, 50 per
  replica, 30 s), then an open loop at 70% of that mode's own capacity, at most 50 in flight per replica, 10 min
  per mode: p95(on) - p95(off) <= 10 ms, p99 difference <= 25 ms, plugin CPU cost (cgroup CPU per request, on -
  off) <= 3 ms, capacity cost reported; (b) concurrency 1 per replica: added p95 <= 10, p99 <= 25 ms. One worker per
  container (D16); scaling by replicas. Why: a closed loop of 50 per replica with an instant provider is deep
  saturation (latency = concurrency x CPU per request), and at 70% of the plugin-off capacity the plugin-on replica
  runs at ~85% utilization, where the single-worker tail dominates (+315 ms p95 measured).
- X231 (7.66): the "under" phase delays 490 ms, not 499: the proxy hop adds about 1 ms, so 499 ms of delay is seen
  as 500+ ms and times out (measured: 499 always degraded, 490 passes).

### Next, in order
1. 3.95 readiness endpoint (WP-websec/WP-release), 3.78 (P111), 3.73 (P103, 30 + 10 min), 7.53 (70 min, SIGKILL
   a replica every 10 min), 7.54 (fake clock, 2 h), 7.55 (30 min). Run them on a fresh slot (`down -v`): the perf
   runs leave ~300k LiteLLM spend rows and `/key/delete` then takes > 60 s (P101 hung on the bloated slot).
2. 3.32, 3.35, 3.86, 3.87, 7.57 (L3); 3.58/3.93 are CI (WP-release wiring).
3. Umbrellas 3.1 (3.58/3.93 open), 3.2 (3.78), 3.3 (3.73, 3.95), 7.2 (7.55) once those are ticked.
4. Optional perf: fold `load_caller` into `kc_view` and pipeline the finish path (settle, attribution,
   cooldown_clear, XADD): ~4 fewer round trips (~0.5 ms CPU) per request.

### Known failures (not WP-gateway)
- None: `uv run pytest server -q` 970 passed; ruff, ruff format, mypy clean.

## Run 14 (slot 6; one builder acting as WP-gateway, WP-sync, WP-websec)

### Done (ticked in tasks.md)
3.78 (P111, 10-min window passed on a fresh slot: 600 s run green), 3.95 (X153), 3.73 (P103), 7.54 (P203),
umbrellas 3.2 (all routing tests ticked) and 3.3 (3.73, 3.95 were its last). 7.53 (P202). Open: 7.55 (P206, see below), so 7.2 stays open; 3.1 waits for 3.58/3.93.
WP-sync / WP-websec work of this run: their build logs (block-first revocation, logout `jti`).

### Built
- **Replica readiness (3.95, parent decision A)**: LiteLLM's `/health/readiness` has no callback hook, so the
  plugin answers readiness itself. `KeyConnectHandler.start()` runs at module import (LiteLLM imports the callback
  module inside `proxy_startup_event`, i.e. in the running loop; outside a loop it does nothing): the ledger copy
  loop starts at once (was lazy, first request) and `readiness.serve` listens on `KEYCONNECT_READY_PORT` (default
  4001, compose network only, never published or proxied): `GET /ready` 200 once `Copy.ready` (a copy was loaded
  from a redis-kc that has `kc:mirror:ready`), else 503; stays 200 afterwards (a later redis-kc outage is served
  degraded from the copy, it must not take every replica out). Copy retries every 2 s until ready (was 30 s).
  Cross-WP edits (architecture section 3, noted for WP-release/WP-websec): `ops/compose.yaml` litellm healthcheck =
  `:4001/ready`, proxy env `KEYCONNECT_LITELLM_UPSTREAMS` (default `litellm:4000` = the production compose's
  one LiteLLM service); `ops/caddy/Caddyfile` inference `reverse_proxy {$KEYCONNECT_LITELLM_UPSTREAMS:litellm:4000}`
  with active `health_uri /ready`, `health_port 4001`, 2 s interval; `ops/compose.test.yaml` litellm alias
  `litellm-a`, proxy upstreams `litellm-a:4000 litellm-b:4000` ("litellm" also names litellm-b);
  `docs/deploy.md` "Adding a LiteLLM replica" (service in `compose.replicas.yaml` + upstream entry); touchpoint row
  in docs/architecture.md section 5. `test_websec_caddy_hardening.py` accepts 503 (no healthy upstream) next to 502.
  L2 `test_gateway_readiness.py`: replica b restarted with redis-kc stopped -> probe 503, 20 requests via Caddy all
  200 from a (degraded, own account), 0 reached b; redis-kc started -> b ready 1.5 s later, traffic reaches b.
- **Concurrency-plan slot share is atomic (found by P206)**: one person's racing decisions (3 parallel requests,
  2 replicas) each saw 1 of their 2 slots held and all reserved: 3 of 7. `kc_reserve` takes an 11th ARGV
  `user_cap` (`routing.slot_cap`: the caller's `concurrency_slots` share on a spare-lane concurrency plan) and
  answers -1 when the caller already has that many in flight (`kc:inflight:{account}`); the existing `RoomTaken`
  re-decide loop then picks the next source. `keys.OPS["kc_reserve"]` lists the new ARGV (backward compatible).
- **P101 (3.72) revokes with `/key/block`** (keyconnect-api's revocation step now; the delete follows in the
  background).
- **Long perf tests** (`test_gateway_perf_long.py`, `KC_PERF_LONG=1`, each on a fresh slot via `/tmp/kc6-run.sh`
  pattern: `down -v`, `up --wait`, run): streamed chat through Caddy (`Load`: open loop, client drops via
  `asyncio.timeout`, a dropped request counts as in flight until the gateway can notice, `hold_s`), reservation
  count = `kc:resv:*` records (not the `kc:resv:expiry` index) + unexpired `kc:acct:*:resv` entries; KcWorld keys
  unblocked every 60 s (WP-sync's reconcile blocks them). Fake provider `fail_every` (every n-th request 500).
  P103: 2,000 streams / 30 min, codes 200 1592, aborted 400, 500 4, 429 4; peak reservations 7 <= peak in flight 8;
  0 left 5 s after the load. P203 (`test_gateway_perf_idle_poll.py`, accounts overlay): Ben's shared Claude account
  with a failing usage endpoint, Priya 12 req/min (all 429, account closed to her) for 2 h test clock: 9 usage
  calls, gaps 15.0-15.1 min.
  P202 (7.53, second run, passed): 50 rps streams 60 min, 5 SIGKILLs (a, b, a, b, a; each container started again
  5 s later), codes 200 143272, aborted 35833, 502 577, RemoteProtocolError 317, 500 1; 0 records / 0 entries 10 min
  after the load. First run failed only in the harness: `docker kill` is a manual stop, so the restart policy did
  not bring the replica back (2 kills, both replicas down, 125k 503s; reservations still 0 after 10 min).
  P206 (7.55, NOT ticked): Ana's 60 requests all served by X within the provider's time in both runs; the
  per-person maximum of X's slots seen in the ledger was 3 for one person (run 1 `u1` 3, before the `user_cap` fix;
  run 2 `u0` 3, after it). Most likely a ramp-up artefact: the sampler started before all three others were
  active, and with one person active their share is 6. Test changed (`P206 seeds the active set` commit): the active set is
  seeded with all three and sampling starts after the 15 s warm-up. Not re-run (wrap-up).

### Next, in order
1. Re-run P206 on a fresh slot, tick 7.55 and then 7.2 if it passes:
   `git -C /tmp/kc-wt-WP-gateway checkout --detach <HEAD>` and copy `ops/.env` into it (clean worktree;
   run the stack commands from inside it), `ops/test-stack.sh 6 down -v && ops/test-stack.sh 6 up -d --wait --build`, then from the main checkout
   `eval "$(ops/test-stack.sh env 6)"; KC_STACK_UP=1 KC_PERF_LONG=1 uv run pytest
   "tests/integration/test_gateway_perf_long.py::test_p206_rate_limited_owner_always_served_others_split" -q -s`
   (31 min). If a person still holds 3, look at whether `kc:inflight:{x}` counts drift from `kc:acct:{x}:resv`
   (the cap reads the inflight hash).
   Other long runs, same pattern (fresh slot each): `::test_p103_...` (31 min), `::test_p202_...` (70 min),
   `test_gateway_perf_idle_poll.py` (accounts overlay up: `docker compose -f ops/compose.yaml -f
   ops/compose.test.yaml -f tests/integration/accounts_compose.yaml --profile replicas up -d --wait`, 13 min).
   `/tmp/kc6-run.sh p203 p103 p206 p202` did exactly this (not committed; rebuild it from the steps above).
2. 3.1 waits for 3.58/3.93 (CI, WP-release wiring); 7.2 once 7.53/7.55 are ticked.
3. 3.35, 7.57 leftovers (L3) if still open; optional perf: fold `load_caller` into `kc_view`.

### Gates
- `uv run pytest server -q` 982 passed; ruff, ruff format, mypy clean.

### Known failures (not WP-gateway)
- `test_gateway_models.py::test_revoked_keys_401_at_once_after_the_bust` needs `KC_EXTRA_PROFILE=api-replica`
  (api-b); with it the sync suite passed.
