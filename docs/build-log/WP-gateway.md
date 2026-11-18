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
