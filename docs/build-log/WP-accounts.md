# WP-accounts build log

## Security review 14.2 fix run (slot 4; one builder acting as WP-websec, WP-accounts, WP-sync, WP-release)
Ticked: 14.2 (all 7 mediums fixed, each with a test written first and seen failing). Per-finding resolution with
commits: `openspec/changes/archive/2026-11-20-build-keyconnect-gateway/reviews/security-review-14.2.md` "Resolution".
Commits: `3785164` (M7), `fbb6448` (M6), `56a10e1` (M1 M2 M3 M5), `439766b` (M4), `e6b1605` (L1-L5, L9),
compose.test limits, docs. Full `uv run pytest server` 957 passed. L2 on slot 4 (clean worktree, accounts overlay):
websec caddy/hardening/bff/logs/gate/keys/events/clientip/downloads/litellm_sso, web_session, sync_realm,
gateway_models, accounts logins/refresh/identity/quota, gateway_fetch_caps green; `test_revoked_keys_401_at_once_after_the_bust`
needs `KC_EXTRA_PROFILE=api-replica` (api-b), not run.
### WP-accounts part
- `ProviderClient(transport=None, resolver=outbound.system_resolve, private_hosts=frozenset())`: every call via
  `outbound.fetch` (hosts = `oauth.provider_hosts(d)`; refused -> `retry`/"host refused", body cap -> "answer too
  large"). `api_base_allowed(d, base)`: Copilot exchange base https on `deployment.apiBaseHosts`; copilot.json v3.
- Definition URLs `identity.url`, `quota.usageUrl`, `models.url` must be https.
- L2: `accounts_compose.yaml` sets `KEYCONNECT_TEST_OUTBOUND_PRIVATE_HOSTS=fake-oauth` (honoured only with the test
  clock, `service._test_private_hosts`). L1 `provider` fixture uses a transport + public resolver.
- L5: `_dup_attempt` shared by OAuth and pasted-key duplicates (pasted: 409, audited, 6th/hour 429).
- Body field caps: `provider_id` 100, `api_key` 4096, `redirect_url` 8192.
- Follow-up for WP-gateway: count_tokens forwards to the credential's `api_base` with plain httpx.

## Run 7 (slot 2, run by the WP-sync builder)

### Ticked this run
5.21 (WP-sync test of our route), 6.3, 6.23, 6.34, 6.41.

### Built this run
- `GET /api/app/accounts` calls `who.require_group()` (identity "exactly one group": no group / 2 groups get 403 and
  no accounts); L1 `test_5_21_app_accounts_needs_exactly_one_group`, `test_web_group_scope` line flipped 200 -> 403.
- 6.41: `client/ui/js/app.js` `otherRow` maps the server reason "Needs sign-in" to "<first name> needs to sign in
  again" (the one string); `test.fail` dropped from `tests/e2e/accounts-relogin.spec.ts`, both tests green.
- 6.23: WP-gateway 83bc6a0 lets the provider 401 reach the client; strict xfail removed, green. 6.34 green (xfail
  removed by WP-gateway 889b411), conformance `test_accounts_claude.py` 3 passed.
- `fault_litellm.py`: `POST /_fault/delay {seconds}` (WP-sync 5.98), reset clears it.
- **Reasoning capability flags (parent bug from conformance)**, commit 845e8c7: definition field
  `deployment.modelInfo` (dict of bool LiteLLM flags) merged into the deployment `model_info` by `new_body`; kimi,
  zai_glm, copilot v2 carry `supports_reasoning: true`. L1 2 tests, L2 `test_accounts_reasoning.py`: Kimi (device
  login on fake-oauth) Responses/Chat/Messages reasoning 200; GLM Messages `thinking` 200.
  Finding (repro = `test_glm_chat_and_responses_reasoning_reach_the_provider`, strict xfail): GLM Chat
  `reasoning_effort` / Responses `reasoning` -> 400 "anthropic does not support parameters: ['reasoning_effort'],
  for model=glm-4.6". The wildcard deployment's model_info registers in LiteLLM's cost map under the backend key
  `anthropic/*`; the anthropic param check looks up `glm-4.6`/anthropic, so the flag cannot help. Deployment
  `litellm_params.allowed_openai_params: ["reasoning_effort"]` gives 200 but also sends the raw `reasoning_effort`
  to Z.ai next to `thinking` (rejected by parent). Parent decision: WP-gateway adds served-map entries under the
  backend key (e.g. `anthropic/glm-4.6` with supports_reasoning). Kimi in the real wildcard shape passed even
  without the flag (the conformance 400 needs its exact-name `kc-model` group). Existing deployments get the flag
  only when recreated (reconcile hashes only `kc_*` fields).

### Next, in order
1. Tick 6.4 when the GLM strict xfail flips (WP-gateway served map) — then every provider has a passing reasoning
   conformance path; remove the xfail marker.
2. 6.42 manual only.

## Run 6 (slot 5, Docker restarted: slot rebuilt from a clean worktree of HEAD)

### Ticked this run
3.39, 6.2. Commit a68fc2b also carried WP-desktop's own uncommitted ticks 12.3 / 12.73 in tasks.md (file-wide
`git commit -- tasks.md`); they were already ticked by WP-desktop, nothing of theirs changed.

### Built this run
- **3.39 (E143)** `tests/conformance/test_accounts_claude.py::test_3_39_plugin_on_and_off_send_the_same_request`: the
  6.34 request through the gateway, then through a throwaway plain LiteLLM (`docker run --rm`, the slot's gateway
  image by id, own JSON config: one static `anthropic/<aid>` deployment, no `callbacks`, no DB) at the same fake
  provider: upstream body and all headers identical (same OAuth token in both, so it is compared too). Green.
- **6.41 server half**: `refresh.notify_status(session, a)` sends `account.changed` to the owner and every member of
  the account's group (was owner only, so Priya's "Ask Kenji" row never reloaded); used by `_set_status` (refresh,
  needs_login) and the re-login completion in `logins.py`. Unit `test_6_41_group_members_hear_needs_login_and_its_end`.
- **6.41 L3** `tests/e2e/accounts-relogin.spec.ts` (desktop view on the fake origin, `sharing-desktop.ts` helpers):
  "Ask Kenji" disabled after `account.changed` needs_login, enabled after `active`, same document (no reload): passes.
  Second test, row text "Kenji needs to sign in again": `test.fail` (expected fail). **Not ticked** until it flips.

### Obsolete after spike (spec to amend)
None among WP-accounts' tasks. The only spike-fallback task of ours, 3.38 (ChatGPT/Copilot deployment shape by
spike flag), was ticked in run 1; spike 2.10 chose the Copilot fallback (`openai/` deployment + Copilot headers) and
`custom_llm_provider: chatgpt` for ChatGPT, both built. No fallback-only task left to skip.

### For other WPs
- **WP-sharing / WP-desktop (6.41)**: spec (subscription-accounts "Refresh token revoked", desktop-client "Owner
  needs sign-in") wants the row to say "Kenji needs to sign in again"; `sharing/asks.why_not_askable` answers
  "Needs sign-in" and `client/ui/js/app.js` `otherRow` shows `owner · reason`. Either reason
  `f"{first} needs to sign in again"` or the view maps it; then drop the `test.fail` line in
  `tests/e2e/accounts-relogin.spec.ts` and tick 6.41.
- **WP-gateway**: 6.23 (401 to the client) and 6.34 (client headers forwarded) xfails unchanged, see run 5.

### Next, in order
1. Tick 6.23 / 6.3 when WP-gateway's 401 xfail flips; 6.34 / 6.4 when the header-forwarding xfail flips (or the
   spec is amended to "LiteLLM forwards no client headers").
2. Tick 6.41 when the row text expected-fail flips (WP-sharing / WP-desktop).
3. 6.42 is manual-only (OS notification click opens the provider login): a human check, never ticked by a builder.

### Known failures / flakes
- Full accounts L2 run (26 min, host load average 31-37): `test_6_40` (P205 storm) got 570 client ReadTimeouts and
  `test_3_37` (right after it) saw no refresh within 60 s; both pass when run alone (6.40: 194 s, refreshes 60 s
  apart). Load flake, not code. 37 passed + 2 xfailed otherwise.
- `ruff format --check`: 4 files of other WPs (db/models.py, settings.py, test_db.py, test_migrations.py).
- Slot image tags `keyconnect/*:s5` disappeared mid-run (someone pruned/retagged); rebuild with the overlay:
  `docker compose -f ops/compose.yaml -f ops/compose.test.yaml -f tests/integration/accounts_compose.yaml
  --profile replicas up -d --wait --build` from `/tmp/kc-wt-WP-accounts` (the accounts L2 needs that overlay;
  `ops/test-stack.sh` alone skips every accounts L2 test with "fake-oauth not running").

## Run 5 (slot 5)

### Ticked this run
3.37, 6.26, 6.27, 6.29, 6.40, 6.46, 6.50 (6.11 / 6.58 went to WP-desktop, parent decision). New L2 modules
`test_accounts_reauth.py` (3.37, 6.23, 6.40, 6.46; 6.23 401-to-client half strict xfail) and
`test_accounts_inactive.py` (6.26, 6.27, 6.29, 6.50), conformance `tests/conformance/test_accounts_claude.py` (6.34,
1 pass + 1 strict xfail); all green on slot 5 before Docker failed. New L1: `test_gateway_signals.py` (5),
`accounts/test_accounts_signals.py` (3), 2 route tests (device-code fallback, stale window).

### Built this run
- **Signal-stream dispatcher** `keyconnect_api/gateway/signals.py` (parent-approved shared file, WP-gateway adds its
  kinds): `register(kind, handler)`, XREADGROUP `keyconnect-api`, ack after the handler succeeds, failed entries
  retried on the next pending scan, kinds with no handler stay pending (not acked), malformed/newer known kinds logged
  + acked; no XAUTOCLAIM of other replicas' pending entries (a lost refresh ask is re-asked by the plugin after 60 s).
  Registered last in `services.py`. `accounts/signals.py`: `refresh` -> `request_refresh`, `window` -> `quota.persist`
  (snapshot row only, observed at the signal ts, older never replaces newer; the plugin already wrote redis-kc).
- WP-desktop requests: commit **f190a9f** `Provider.device_code_fallback`, `LoginStart.use_device_code` (ChatGPT
  definition v2 has a `device` block + `deviceCodeFallback: true`; `device` is in `unverified`: Codex device auth may
  not be RFC 8628); commit **7f67d0f** account views: window `known: false` when the snapshot is older than
  min(2 window lengths, 2 h) (`quota.stale`).
- fake_oauth records the caller address (`client`, only in `/_control/calls?raw=1`, like `t`).

### Decisions taken (review)
- 6.40 (P205): the dev machine cannot push 100 req/s through both replicas (PoolTimeouts, client hang); the client
  keeps at most 100 requests in flight and sheds the rest (`IN_FLIGHT`); asserted: >= 1 answer/s, refresh calls <= 4,
  >= 55 s apart (the plugin throttles the ASK to 60 s; the provider call follows after stream + refresh latency, seen
  58.8 s apart), status active.
- 3.37: the refresh after expiry is asked by the gateway (expired token in use) and done by keyconnect-api; the test
  checks no token-endpoint call comes from a LiteLLM container IP.
- 6.34: LiteLLM adds `stream: false` to the body and `anthropic-dangerous-direct-browser-access: true` with an
  `sk-ant-oat` token (its own OAuth code); both accepted as "LiteLLM's OAuth value".

### For other WPs
- **WP-gateway**: (1) a provider 401 whose retry finds no other account answers 429 `keyconnect_no_room`; spec wants
  the 401 to reach the client (6.23, gateway-runtime "Refresh rate limit"): `test_6_23_401_reaches_the_client` is a
  strict xfail. (2) LiteLLM does not forward client headers (`x-pi-session`), 6.34 says upstream headers = client
  headers + auth: `test_6_34_client_headers_reach_the_provider` strict xfail (needs `forward_client_headers_to_llm_api`
  or a decision). (3) Add your `cooldown` / `empty_output` / `actual_cost` handlers with `gateway.signals.register`.
- **WP-desktop**: device-code fallback (f190a9f) and stale `known` (7f67d0f) are in.

### Next, in order
1. Once Docker is back: re-run the accounts L2 regression (`tests/integration/test_accounts_*.py`, 37 tests); the last
   run broke mid-way when Docker's filesystem went read-only (postgres exit 139), not on our code. Then
   `uv run pytest server -q` (needs Docker Postgres) once.
2. Tick 6.23 and 6.34 when the WP-gateway xfails flip; 3.39 (plugin on vs off: needs a LiteLLM without callbacks,
   WP-gateway's `litellm_faults` throwaway LiteLLM); then 6.2 / 6.3 / 6.4 umbrellas.
3. 6.41 (L3), 6.42 (manual).

### Known failures (not ours)
- `ruff check`: I001 in `tests/integration/websec_seats.py`; `ruff format --check`: 4 files of other WPs.
- Docker paused by the parent (host disk full): accounts L1 needs a Docker Postgres too, so only the fakeredis L1
  (`test_gateway_signals.py`) ran after the pause; accounts L1 135 + routes 8 passed before it.

## Run 4 (slot 5)

### Ticked this run
7.1, 7.4, 7.13, 7.58, 6.13, 6.38, 6.45, 6.54. L1 accounts 138 tests (new `test_accounts_allowlist.py` 6); new L2
modules `test_accounts_quota.py` (4), `test_accounts_identity.py` (2), `test_accounts_routing.py` (1), plus 6.38 in
`test_accounts_disconnect.py`; all 30 accounts L2 tests green on slot 5. `uv run pytest server` 796 green.

### Built this run
- **WP-sharing 8.41 served:** `disconnect.disconnect` sets the status under the row lock, then calls
  `sharing.account_gone(s, account_id)` (inline gift/ask/queue SQL removed). Gift end reason is now
  `account_removed` (the frozen `gift.ended` enum); asks close with `account_disconnected`. 8.41 now XPASSes
  (strict) on slot 5: **WP-sharing must drop the xfail marker and tick 8.41.** The unit `deps` fixture also wires
  sharing's service deps and drains its after-commit hooks.
- **Per-account model allow-lists** (parent-approved; were missing, so every real account 404'd in the strategy):
  `accounts/allowlist.py`. Definition field `models {url, headers, auth bearer|x-api-key, format data|google}`
  for claude, anthropic_api, openai_api, deepseek, mistral, openrouter (`models.url` in `unverified`); others
  (copilot, gemini, kimi, chatgpt, zai_glm) use every served-catalog model of the prefix (choice (a)). Asked at
  connect (`create_account`, failure = catalog fallback), then hourly + per-account jitter (runner tick), ETag;
  writes `accounts.models`, `kc:acct:*:models`, one `/model/update` of `kc_models` only on change. Dated ids
  (`claude-sonnet-4-5-20250929`) also allow their alias. Reads `catalog.served._map` (no public iterator;
  WP-gateway may add one). `ProviderClient._send_h` returns headers.
- fake_oauth: model list for any GET path ending in `models` (ETag/304, `models` settable via `/_control/script`,
  kind `models`). The fake_provider route the parent allowed was not needed (`POINT_AT_FAKE` sends https URLs to
  fake-oauth).
- **Reconnect after an admin removal = new account** (G26): on login completion an own `removed` row with that
  provider identity becomes `disconnected` (credentials dropped) and a new account is created; someone else's
  `removed` account still answers the generic duplicate.
- L2 admin delete must wait for both LiteLLM replicas to drop the deployment (`test_sync_deployments.settled`)
  before the reconcile pass, else the api's `litellm` name may hit the replica that still lists it.

### For other WPs
- WP-gateway: header snapshots are in redis (`kc:win`) only; persisting them to `quota_snapshots` and 6.23/6.40/6.46
  still wait for the signal-stream consumer (`gateway/**`) calling `accounts.quota.record` / `refresh.request_refresh`.
- WP-sharing: queue normalization keeps the owner's own item for a `removed` account (skipped, per spec), only the
  receiver's gift item goes; `accounts/views.py` still labels gifts with the shortest window (their note).

### Next, in order
1. 6.23, 6.40, 6.46 once WP-gateway's signal consumer exists (refresh requests from 401s).
2. 6.50 (admin disable + pinned gift turn + ask "Paused by an admin"), 6.27 (gift resumes after re-login), 6.29
   (disabled owner re-enabled), 6.26 (group move; WP-sync re-mirror, see WP-sharing's 8.24 note). Reuse
   `test_accounts_routing.keys` (LiteLLM key with `kc_user`) and `test_accounts_identity.priya`.
3. 3.37, 3.39, 6.34 (gateway conformance with Claude); tick 6.2 / 6.3 / 6.4 when their L2 tests are all green.
4. 6.11, 6.58 cargo tests (WP-desktop `client/**`): ask the parent. 6.41 (L3), 6.42 (manual).

### Known failures (not ours)
- `ruff format --check` flags 5 files of other WPs (db/__init__.py, db/models.py, settings.py, test_db.py,
  test_migrations.py).

## Run 3 (slot 5)

### Ticked this run
6.19, 6.20, 6.30, 6.31, 6.32, 6.33, 6.39, 6.47, 6.48, 6.49, 6.51, 6.56, 6.57 (L2: `test_accounts_refresh.py` 10 tests,
`test_accounts_disconnect.py` 3 tests, all green on slot 5). L1 accounts now 134 tests (13 in `test_accounts_quota.py`);
plugin `test_quota_headers.py` 8 tests; `uv run pytest server` 762 green.

### Built this run
- `/api/app/accounts`, `/api/app/logins*`, `/api/app/providers` were already real (run 2); told the parent so WP-desktop
  can drop its stubs.
- L2 harness: `tests/integration/fault_litellm.py` = transparent proxy in front of LiteLLM's management API, the
  overlay points keyconnect-api's `LITELLM_URL` at it (`litellm-fault` service); `POST /_fault {path, statuses}`,
  `GET /_fault/calls` (with `/model/*` bodies: LiteLLM never shows `api_key` back, the write body is checked instead).
  fake_oauth: scripted status 0 = connection dropped mid-answer (TCP reset stand-in); `usage` kind for
  `*/oauth/usage`, `*/wham/usage`, `*/copilot_internal/user` (404 unless scripted).
  A refresh in L2 = `refresh_account` in a separate `compose exec` python process (a "worker"); the api runner
  (5 s tick) does retries on the test clock. Do NOT `compose up` mid-test (it recreated fake-oauth -> new port);
  restart + poll `ps --format {{.Health}}` instead.
- `keyconnect_plugin/quota_headers.py` (parent-approved new file in WP-gateway's tree, owned by WP-accounts):
  `parse(kind, headers, now_ms) -> [WindowReading(window, used_pct, reset_ms, length_s)]`, kinds
  `anthropic_unified` (5h/7d utilization fraction + reset epoch s) and `codex` (primary/secondary used-percent,
  window-minutes, reset-after-seconds | reset-at); malformed/missing values skip that window, never raise.
- `accounts/quota.py`: `parse_usage` (`anthropic`, `wham`, `copilot` bodies), `record` (upsert `quota_snapshots`
  + `Ledger.observe_window`), `poll` (failure/timeout/bad body leaves snapshots), `poll_due` in the runner tick.
  Definition field `quota.usageFormat` added (claude/chatgpt/copilot; in `unverified`). `ProviderClient.usage`.
- Mirror writes `kc:acct:*` field `quota_headers` (definition `quota.headers`; deleted when `none`), from
  `definitions.quota_headers(id)`: memo of the last `active()` read in this process, else shipped.

### For WP-gateway (parent relays)
- Success hook: `kind = acct["quota_headers"]` (absent = no parsing); `for r in quota_headers.parse(kind,
  response_headers, now_ms)`: `Ledger.observe_window(account, r.window, r.used_pct, r.reset_ms, "header", now_ms,
  r.length_s)` and emit the snapshot on the signal stream; keyconnect-api persists it with
  `accounts.quota.record(deps, account_id, readings, "header")`. Please add the `quota_headers.py` row to
  `server/plugin/AGENTS.md` (your file).
- `request_refresh` still has no caller (signal consumer not built): 6.23, 6.40, 6.46 wait for it.

### Next, in order
1. L2 quota 7.4, 7.13, 7.58 once the success hook calls `quota_headers` (7.58 can go now: fake `usage` with
   `delay_s` 35 then 500, check snapshot unchanged and next poll at +15 min on the test clock). Tick 7.1 with them.
2. 6.23, 6.40, 6.46, 6.13 (need WP-gateway's signal consumer / routing through the gateway); 6.26, 6.27, 6.29, 6.38,
   6.50 (WP-sharing/identity flows); 6.54 (dup limiter TTL is real time).
3. Tick 6.2 / 6.3 / 6.4 once their remaining L2 tests pass; 3.37, 3.39, 6.34 (gateway conformance with Claude).
4. 6.11, 6.58 are cargo tests (WP-desktop `client/**`): ask the parent.

### Decisions taken in run 3 (review)
- 6.19 deviation: the refresh row lock covers the provider call AND the LiteLLM `/model/update` (~3 s on the stack),
  so run 1 uses a 4 s provider delay (whole hold < 10 s) instead of 9.9 s; run 2 (10.1 s -> waiter dropped) as spec.
  Moving the deployment write out of the lock would need a second locked phase; not done (simplicity).
- Retries back off per failure (30, 60, 120 ... s): 6.48/6.56 check 30 s then 60 s on consecutive failures.
- Idle polling: nobody records who waits for an account, so every shared percent-plan account with unknown usage
  (no snapshot, or older than min(2 window lengths, 2 h)) and a usage endpoint is polled every 15 min. Two api
  replicas may both poll once in a race (GET/SET on `kc:api:job:quotapoll:{id}`, value = next due on the test clock).
- Copilot usage uses the GitHub token with the `token` scheme; its monthly window is `1mo` (30 days),
  used = 100 - premium `percent_remaining`, reset = `quota_reset_date`.

## Run 2 (slot 5)

### Ticked this run
6.8, 6.9, 6.12, 6.15, 6.35, 6.43, 6.44, 6.52 (L2, `tests/integration/test_accounts_logins.py`, 9 tests green on slot 5).
L1 now 118 tests in `server/api/tests/unit/accounts/` (all green).

### Built this run
- Routes: `routes/app/accounts.py` (providers, own accounts, API-key add, disconnect, logins start/status/redirect/
  cancel; device poller spawned on start; `LoginStatus.authorize_url` added for "Reopen browser") and
  `routes/web/accounts.py` (group scope, 404 outside); read models in `accounts/views.py`. openapi regenerated.
- `accounts/disconnect.py`: unroutable at once (status `disconnected` + mirror), gifts ended / asks closed /
  queue rows deleted directly on WP-sharing's tables (no sharing function exists yet), `/model/delete` then
  credentials; failed delete retried 30 s doubling to 15 min (state on the credential row:
  `refresh_failures` + `next_refresh_at`). Listed as status "removed" until the delete succeeded.
- `accounts/runner.py` registered in `services.py` (`accounts`): definitions to DB, pending-pair recovery at
  start, 5 s tick (due refreshes: 80% when used via `kc:active` max score or `last_used_at`, keep-alive when
  idle, disabled-owner 30-day cutoff, backoff after failures; expired-while-failing -> refresh_failing; unsynced
  token write retries; disconnect retries; hourly expiry check).
- `refresh.push_unsynced(_due)` (6.57 logic): failed `/model/update` retried 30/60/... s; mirror keeps the old
  `token_expires_ms` and `refresh_failures=1` (so only "expired while failing" applies, never 3-fails/15-min);
  DB status refresh_failing once the held token expired; success = one update with `api_key` + expiry.
- L2 harness: `tests/integration/accounts_compose.yaml` overlay (fake-oauth over TLS, api trusts it via
  `SSL_CERT_FILE`); start slot 5 with
  `eval "$(ops/test-stack.sh env 5)"; docker compose -f ops/compose.yaml -f ops/compose.test.yaml -f tests/integration/accounts_compose.yaml --profile replicas up -d --wait --build`
  then `KC_STACK_UP=1 uv run pytest tests/integration/test_accounts_logins.py`. Users come from websec's
  Keycloak fixtures + `desktop_token`; `full_sync()` if the SPI event is slow. `POINT_AT_FAKE` (in the test
  module) inserts a higher-version definition per provider pointing every https URL at `https://fake-oauth:9443`
  (Claude api_base -> `http://fake-provider:9000`). DB reads/seeding via `compose exec keyconnect-api python`.

### Next, in order
1. More L2 in new modules (reuse fixtures from `test_accounts_logins.py`): disconnect 6.30/6.49/6.51 (seed gift/ask/
   queue rows via exec; LiteLLM 500 needs a way to fail `/model/delete`: e.g. make the deployment id unknown or
   ask WP-gateway for a fault hook; test clock drives `next_refresh_at`, runner ticks every 5 s real time);
   refresh 6.19, 6.20, 6.23, 6.31, 6.32, 6.33, 6.39, 6.40, 6.46-6.48, 6.56, 6.57 (fake `/_control/script` kinds
   `refresh`, `token`; `delay_s`); 6.13 routable via gateway (`kc` world + fake-provider); 6.26, 6.27, 6.29, 6.38,
   6.50 need WP-sharing/identity flows; 6.54 needs the dup limiter on the test clock (redis TTL is real time).
2. Quota 7.1 (header parsers `anthropic_unified`/`codex`, usage fetchers, `kc:win:*` + `quota_snapshots`,
   freshness, idle polling) then 7.4, 7.13, 7.58. Check with WP-gateway where response headers are parsed.
3. Tick 6.2 / 6.3 / 6.4 once their remaining L2 tests pass; 3.37, 3.39, 6.34 (gateway conformance with Claude).
4. 6.11, 6.58 are cargo tests (WP-desktop's `client/**`): ask the parent.

### Decisions taken in run 2
- Disconnect ends ties itself on `gifts`/`asks`/`queue_items` (reason `account_disconnected`); WP-sharing may
  replace it with a sharing function and must re-mirror its redis queues (the strategy already skips the account
  since `kc:acct:*` is gone).
- A disconnected account whose deployment delete has not succeeded is listed with status `removed`.
- Own accounts list needs no group; starting a login or adding an API-key account needs exactly one group.
- `limit_min_pct` = max(10, active pct gifts rounded up to 5); `limit_max_pct` = min(group highestLimit,
  providerHighestLimit); both null for rate_limited/unlimited plans. Windows come from `quota_snapshots`;
  gift `window_label` = shortest known window ("every week" for USD or none known).

## Run 1 (slot 5, stack never started: all work so far is L1)

### Done (ticked in tasks.md)
6.1, 6.5, 6.6, 6.7, 6.10, 6.14, 6.16, 6.17, 6.18, 6.21, 6.22, 6.24, 6.25, 6.28, 6.36, 6.37, 6.53, 6.55, 3.36, 3.38,
3.40, 7.40. 94 L1 tests in `server/api/tests/unit/accounts/` (all pass; `uv run pytest server` 470+3 green).

### Built (see `server/api/src/keyconnect_api/accounts/AGENTS.md`)
- Provider definitions as data (`providers/*.json`, 11 providers), contract test per provider, DB versioning
  (`provider_definitions`, highest active version wins, so a changed endpoint needs no app release).
- OAuth: PKCE S256 (verifier sealed in `pending_logins`), state hash bound to user + login, 10 min from start,
  single use under a row lock, 3 pending per user (device code counts), loopback host/port/path checks, RFC 8628
  device code with `slow_down` +5 s and `expires_in`, Copilot token exchange, provider account id.
- Accounts: create (wildcard deployment `<prefix>/*`, token only in `api_key`), re-login, duplicate check after
  login (generic message, audited, `kc:api:dupacct` 5/hour then 429), API-key accounts with budget/fee rules,
  new-account defaults, redis-kc mirror.
- Refresh: credential row lock with 10 s `lock_timeout` (dropped on timeout), re-read, pending pair on its own
  connection + recovery, error classes (only `invalid_grant` / GitHub 401 on exchange = needs login,
  `invalid_client` alerts), backoff, refresh failing, notifications through `identity.tenancy.notify`
  (no-op until WP-sharing's `notify.emit` exists), `/model/update` with only `api_key` + `kc_token_expires`.
- Frozen `credentials.credential_for` (WP-gateway request), documented in architecture section 3.

### Next, in order
1. Routes `routes/app/accounts.py` (providers, accounts, logins start/status/redirect/cancel, API-key create,
   disconnect) and `routes/web/accounts.py`; add `authorize_url` to `LoginStatus` (additive) for "Reopen
   browser"; regenerate `openapi.json`. Spawn the device poller from start-login.
2. Background service (register in `services._register_all`): `definitions.sync_to_db` at start, recover pending
   refreshes, scheduler loop (due refreshes via `schedule.is_due` with last use from `kc:active:{account}`,
   keep-alive with disabled-owner cutoff, hourly `check_expiry`, `evaluate_failing` at token expiry, retry of
   unsynced deployments with backoff (6.57), reconcile of rows changed by `identity.tenancy` (status/group ->
   mirror + `kc_status`)).
3. Disconnect (6.30, 6.49, 6.51): unroutable at once, `sharing.end_ties`-like ends (needs WP-sharing), delete
   deployment with backoff, then credentials.
4. Quota (7.1, 7.4, 7.13, 7.58): header parsers (`anthropic_unified`, `codex`) and usage fetchers, snapshots to
   `kc:win:*` and `quota_snapshots`; WP-gateway's `Ledger.observe_window` is ready.
5. L2 on slot 5 with `fake_oauth` served by uvicorn (6.8, 6.9, 6.12, 6.13, 6.15, 6.19, 6.20, 6.23, 6.26, 6.27,
   6.29-6.35, 6.38-6.40, 6.43-6.52, 6.54, 6.56, 6.57, 3.37, 3.39, 6.34). Logic is L1-tested; these need the stack.
   Provider definitions must point at the fake: insert a higher-version `provider_definitions` row per test.
6. 6.11, 6.58 are cargo tests (client, WP-desktop owns `client/**`): ask WP-desktop or the parent.

### Decisions taken (record for review)
- **Spec deviation (parent approved):** Z.ai GLM is a key-paste subscription (`login: api_key`, plan
  `subscription_window`, `anthropic/*` at `https://api.z.ai/api/anthropic`); no OAuth source exists. 6.5's
  `zai_glm` half asserts the key path. Parent will update the spec.
- Provider ids: `claude`, `gemini`, `kimi`, `chatgpt`, `copilot`, `zai_glm`, `openai_api`, `anthropic_api`,
  `deepseek`, `openrouter`, `mistral`. One `claude` definition for Pro and Max (default fee 20).
- Model prefixes: anthropic, google, moonshotai (Kimi), openai (ChatGPT, `chatgpt/*` + `custom_llm_provider`),
  github-copilot (`openai/*` + api_base from the exchange + Copilot headers), zai, deepseek, openrouter, mistral.
- Kimi is a device-code login (pi-ai's implementation), not browser. ChatGPT device code not offered yet.
- OAuth constants come from pi-ai's implementations (Claude, Codex, Copilot, Kimi) and gemini-cli (Google);
  9router.md had no endpoints. `unverified` in each JSON lists what still needs a live check.
- Copilot: only the GitHub token is stored; the Copilot token lives only in the deployment, so the stored
  ciphertext never changes (6.31) and `credential_for` returns None for Copilot.
- Pending-login limit hit = 409 `keyconnect_conflict`. Duplicate 429 is raised after the audit row commits.
- Refresh row lock is on `account_credentials` (the pending row is written on a second connection; locking
  `accounts` would block its FK check). Refresh concurrency bounded per process (`Deps.refresh_slots` = 4).
- While a deployment write is unsynced the mirror keeps the old `token_expires_ms`, so the gateway's
  "expired while failing" rule follows the token it actually holds.
- `providerHighestLimit` is looked up by provider id, then by family.
- `docs/architecture.md` (WP-release) got one bullet in section 3 at the user's request (`credential_for`).

### For WP-gateway
- `credential_for(account_id)` exists (`accounts/credentials.py`).
- Gemini (Google AI Pro) needs a plugin `CustomLLM` named `kc_gemini_code_assist`; the deployment is
  `model_name google/*`, `litellm_params {model: kc_gemini_code_assist/*, custom_llm_provider:
  kc_gemini_code_assist, api_base: https://cloudcode-pa.googleapis.com, api_key: <Google OAuth access token>}`.
  Contract as Gemini CLI uses it (unverified here): `POST {api_base}/v1internal:generateContent` and
  `:streamGenerateContent?alt=sse`, header `Authorization: Bearer <api_key>`, body
  `{"model": "<id without prefix>", "project": "<projectId>", "request": <Gemini generateContent body>}`;
  the answer wraps the normal Gemini response in `{"response": {...}}` (per SSE event too). The projectId
  comes from `POST {api_base}/v1internal:loadCodeAssist` (`cloudaicompanionProject`), onboarding via
  `:onboardUser` when absent; WP-accounts can resolve it at login and add it to the deployment
  (`litellm_params.extra_body` or model_info) once the CustomLLM fixes where it reads it.
- Account hash fields written: owner, group, provider, family, plan, status, deployment_id, token_expires_ms,
  refresh_failures, refresh_first_fail_ms, sharing, limit_pct, leftovers, weekly_budget_usd (no parallel_limit yet).

### Mocks to replace
- `identity.tenancy.notify` / `end_ties` (WP-sharing) are no-ops until `sharing.notify.emit` exists.
- Operator alerts are only `Deps.alerts` + an error log; wire to WP-websec's operator alerts.

### Known failures
- Run 2: `server/api/tests/unit/test_routes.py` stub-501 cases for `/api/web/auth/gate/*` and `/internal/authz`
  fail (WP-websec in flight); mypy errors in untracked `catalog/runtime.py` (WP-gateway in flight). Not ours.

## Run 8 (slot 3, combined leftovers builder)

### Ticked this run
6.4, 7.57.

### Done
- 6.4: GLM strict xfail dropped (`test_accounts_reasoning.py`, WP-gateway's served-map entry under the backend key);
  3 passed with the accounts overlay; conformance `test_families.py` + `test_accounts_claude.py` +
  `test_signatures.py` + `test_gateway_gemini_code_assist.py` 19 passed; `test_accounts_logins.py` 9 passed;
  contract tests per provider in L1 `test_accounts_providers.py`.
- Gift label fix (build-deviations "unapproved"): `accounts/views.py` labels percent gifts by the account's LONGEST
  window (spec; was the shortest); L1 assertion in `test_api_key_account_windows_gifts_and_disconnect` (5h + 7d ->
  "every week"), saw it fail first. build-deviations row marked RESOLVED.
- 7.57 (parent decision A): `quota.usage_flips(deps)` runs each runner tick: shared accounts whose usage turns
  known <-> unknown (any snapshot past min(2 window lengths, 2 h), as `views` computes `known`) get one
  `account.changed` {account_id, status, usage_known} to the owner and every group member (`refresh.notify_status`
  now takes extra payload). Last state in redis-kc `kc:api:usage_known:<id>` (30 d TTL), `SET ... GET` so one
  replica sends each transition; the first look sends nothing. L1 `test_accounts_quota.py::
  test_usage_flip_tells_owner_and_group_once_per_transition`; L3 `tests/e2e/accounts-usage.spec.ts` (desktop view on
  the fake origin: "60%" -> "Usage unknown, shared use paused" -> "55%", on the events).
- Not changed (scope): while unknown, `left_pct` still shows the last value (desktop shows the % next to the
  unknown line); the web KPI Accounts tab hides it. Open question for the parent if the desktop should show "?".

### Next
6.42 manual only. Nothing else open for WP-accounts.

## Every LiteLLM provider run (slot 1)

User request: "LiteLLM should have ALL that is API-key based set up at startup. Add them to Connect and add a filter
where users can type." Follow-up (user, via parent): no "Needs admin setup"; multi-field providers get LiteLLM's own
credential fields; by default the sheet shows only straightforward providers (exactly one required secret, the API
key), the rest behind "More providers".

Parent decisions (A-F): (A) fields from LiteLLM's Admin UI form `proxy/public_endpoints/provider_create_fields.json`,
also used to classify straightforward vs more; (B) drop ambient-identity fields (`aws_profile_name`,
`aws_role_name`, `aws_session_name`, `aws_web_identity_token`, `gigachat_auth_url`, `token_exchange_endpoint`,
`token_exchange_profile`, `github_copilot_host`) and require a secret when no base URL is entered; (C) user endpoints
https + public only, http / private / LAN / compose names only via `connect.allowedBaseHosts` (host, `.suffix`,
CIDR), re-resolved and re-checked by the strategy before each request; (D) chat-capable only, LiteLLM's
`chatgpt` / `github_copilot` skipped; (E) one LiteLLM `/health/test_connection` call per connect, hand-written API
keys too, "These details were not accepted by <provider>." for multi-field; (F) SageMaker "Endpoint name" field.

Built:
- `keyconnect_plugin.providers.snapshot` (in `model-map-init`, LiteLLM image): provider list, chat flag, JSON
  registry base URL + key variable, default base from `get_llm_provider` (never for `chatgpt` / `github_copilot`),
  Admin UI fields; all under `no_network()` (sockets, DNS and `validate_environment` raise). Written as
  `<digest>/providers.json` before `current.json`. Pinned copy: `server/api/tests/unit/accounts/fixtures/litellm_providers.json`
  (LiteLLM 1.109.1, 187 providers).
- `accounts/generated.py` (pure) joins it with the models.dev provider data kept per accepted download
  (`md-providers` catalog version: name, env, api, doc). Join: normalised id, key variable, API host, then a
  normalised prefix of >= 5 letters (`nvidia` / `nvidia_nim`). Stored as versioned `provider_definitions` rows
  (`sync_generated`: new version only on change; one LiteLLM drops gets `offered: false`, its accounts keep working).
  Startup and every catalog run (`catalog.runtime.refresh_generated`).
- `/api/app/providers`: logins in delivery order, then every API-key provider A-Z, with `generated`,
  `straightforward`, `needs_base_url`, `key_hint`, `model_count`, `fields`. `POST /api/app/accounts` takes `fields`.
- `accounts/connect_form.py` (field checks), `accounts/keycheck.py` (probe on the cheapest allowed model,
  `max_tokens` 16; authentication / permission / bad request / unreachable refuse, rate limit / timeout / 5xx
  connect), `keyconnect_plugin.basehost` (policy; `kc:cfg:base_hosts` mirror), strategy `_base_refused` for every
  deployment with `kc_user_urls`. Multi-field secrets sealed in the credential payload (`params`, `endpoint`),
  deployment `litellm_params` carry them; never returned or logged.
- Models: catalog models of the prefix; with none, the known endpoint's `/models` (OpenAI-compatible JSON-registry
  providers) or the entered endpoint's `/models` (`models_from_base`: OpenAI-compatible self-hosted, under the
  base-URL policy, no redirects, 10 s, 2 MB); SageMaker allows exactly its endpoint.
- Desktop Connect sheet: "Search providers" (focus on open, by name or id, ArrowDown/Up, Enter, Escape clears then
  closes; focus kept across data re-renders), "Sign in with your plan" / "Use an API key", "More providers", empty
  state, field forms (password / url / JSON + file picker / select, "(optional)"). No CSS change (existing tokens and
  classes only). Web client: lists no connectable providers (only tool config snippets), so no change.
- `server/conftest.py`: every server test fails on a non-loopback connection or `litellm.validate_environment`;
  DNS answers like an offline machine.

Counts (pinned LiteLLM 1.109.1): 136 connectable providers = 11 hand-written + 125 generated; 87 generated are
straightforward, 38 are behind "More providers". No provider needs admin setup.

Not generated, and why: `chatgpt`, `github_copilot` (LiteLLM's own logins; KeyConnect's OAuth definitions serve them),
`openai`, `anthropic`, `deepseek`, `mistral`, `openrouter`, `zai` (hand-written definitions win), `openai_like`
(listed by LiteLLM as a chat provider but its `completion()` has no route for it: found by the L2 test; use
`custom_openai`), text-completion variants and the non-chat providers (vector stores, speech, OCR, observability,
embeddings-only). Google AI Studio is `gemini_api` (id `gemini` is the subscription).

Hand-maintained bits (LiteLLM has no flag for them): `SELF_HOSTED` (providers whose `api_base` LiteLLM lists as
optional because its default is the local host: base URL required), `OPENAI_GENERIC` (`custom_openai` lists models
at the entered endpoint), the ambient-field list, the SageMaker endpoint field. Plans: models.dev and LiteLLM carry
no prepaid marker, so every generated provider is `metered`.

Field source per provider (generated; `!` = required):

Generated: 125 (87 straightforward, 38 behind "More providers"); with the 11 hand-written: 136.

Straightforward (one API key; field source `litellm provider_create_fields.json` unless marked *default*):

`abliteration`, `ai21_chat`, `aiand`, `apertis` *default*, `baseten`, `bigmodel`, `bytez`, `cerebras`, `charity_engine` *default*, `chutes` *default*, `clarifai`, `clf_ai_gateway`, `codestral`, `cognition`, `cohere`, `cohere_chat`, `coralbricks`, `cortecs`, `darkbloom` *default*, `datarobot`, `deepinfra`, `edenai`, `empower`, `fal_ai`, `featherless_ai`, `fireworks_ai`, `friendliai`, `galadriel`, `gemini_api`, `github`, `gradient_ai`, `groq`, `helicone` *default*, `heroku`, `hostinger_router`, `huggingface`, `hyperbolic`, `inception` *default*, `inferenceapis`, `kyma`, `lambda_ai`, `libertai` *default*, `maritalk`, `meta`, `meta_llama`, `minimax`, `modelscope` *default*, `moonshot`, `morph`, `nadir`, `nano_gpt` *default*, `nebius`, `neosantara` *default*, `nlp_cloud`, `novita`, `nscale`, `nvidia_nim`, `opencode_go`, `openinfer`, `ovhcloud`, `parasail` *default*, `perplexity`, `pinstripes` *default*, `poe` *default*, `prism`, `publicai` *default*, `refuseless`, `reka`, `replicate`, `sail`, `sambanova`, `scaledown`, `scaleway` *default*, `scx_ai`, `streamlake`, `synthetic` *default*, `tencent`, `tensormesh` *default*, `together_ai`, `v0`, `vercel_ai_gateway`, `vertex_ai_beta`, `volcengine`, `wandb`, `xai`, `xiaomi_mimo` *default*, `zerogpu`

| Provider | Fields (required!) | Field source |
|---|---|---|
| `ai21` Ai21 | api_base!, api_key | LiteLLM form |
| `amazon_nova` amazon_nova | api_base!, api_key! | default (LiteLLM has no form) |
| `assemblyai` AssemblyAI | api_base!, api_key! | LiteLLM form |
| `azure` Azure | api_base!, api_version, base_model, api_key, azure_ad_token, tenant_id, client_id, client_secret | LiteLLM form |
| `azure_ai` Azure AI Foundry (Studio) | api_base!, api_key! | LiteLLM form |
| `bedrock` Amazon Bedrock | aws_access_key_id, aws_secret_access_key, api_key, aws_session_token, aws_region_name, aws_bedrock_runtime_endpoint | LiteLLM form |
| `bedrock_mantle` Amazon Bedrock Mantle | api_key, aws_access_key_id, aws_secret_access_key, aws_session_token, aws_region_name, api_base | LiteLLM form |
| `cloudflare` Cloudflare Workers AI | api_base!, api_key | LiteLLM form |
| `cometapi` Cometapi | api_base!, api_key | LiteLLM form |
| `custom` Custom | api_base!, api_key | LiteLLM form |
| `custom_openai` Custom Openai | api_base!, api_key | LiteLLM form |
| `dashscope` Dashscope | api_key!, api_base! | LiteLLM form |
| `databricks` Databricks | api_base!, api_key! | LiteLLM form |
| `docker_model_runner` Docker Model Runner | api_base!, api_key | LiteLLM form |
| `gdc` gdc | api_base!, api_key! | default (LiteLLM has no form) |
| `gigachat` GigaChat | api_base, api_key, gigachat_scope, gigachat_access_token | LiteLLM form |
| `hosted_vllm` Hosted vLLM | api_base!, api_key | LiteLLM form |
| `lemonade` Lemonade | api_base!, api_key | LiteLLM form |
| `litellm_proxy` Litellm Proxy | api_base!, api_key | LiteLLM form |
| `llamafile` LMStudio | api_base!, api_key | LiteLLM form |
| `lm_studio` LMStudio | api_base!, api_key | LiteLLM form |
| `microsoft_365_copilot` Microsoft 365 Copilot | client_id, client_secret, token_exchange_scope, token_exchange_audience, api_key | LiteLLM form |
| `oci` Oracle Cloud Infrastructure (OCI) | oci_user!, oci_fingerprint!, oci_tenancy!, oci_region!, oci_compartment_id!, oci_key! | LiteLLM form |
| `ollama` Ollama | api_base! | LiteLLM form |
| `ollama_chat` Ollama Chat | api_base!, api_key | LiteLLM form |
| `oobabooga` Oobabooga | api_base!, api_key | LiteLLM form |
| `petals` Petals | api_base!, api_key | LiteLLM form |
| `predibase` Predibase | api_base!, api_key | LiteLLM form |
| `qwen_ai_platform` Qianwen AI Platform | api_key!, api_base! | LiteLLM form |
| `qwencloud` QwenCloud | api_key!, api_base! | LiteLLM form |
| `sagemaker` Sagemaker | model!, api_base, api_key! | LiteLLM form + Endpoint name (KeyConnect) |
| `sagemaker_chat` AWS SageMaker | model!, aws_access_key_id, aws_secret_access_key, aws_region_name | LiteLLM form + Endpoint name (KeyConnect) |
| `sagemaker_nova` sagemaker_nova | model!, api_base!, api_key! | default (LiteLLM has no form) + Endpoint name (KeyConnect) |
| `snowflake` Snowflake | api_key!, api_base! | LiteLLM form |
| `triton` Triton | api_key, api_base! | LiteLLM form |
| `vertex_ai` Vertex AI (Anthropic, Gemini, etc.) | vertex_project!, vertex_location!, api_base, vertex_credentials! | LiteLLM form |
| `vllm` Local vLLM | api_base!, api_key | LiteLLM form |
| `watsonx` Watsonx | api_base!, api_key, token, zen_api_key, project_id, space_id | LiteLLM form |

Residual risks: the strategy re-resolves a user endpoint before each request, but LiteLLM resolves again when it
connects (a rebinding window of one DNS TTL remains; the address is not pinned). The entered endpoint's `/models` is
fetched with the same check-then-connect window. An accidental real request: one `litellm.validate_environment`
probe on `chatgpt` started LiteLLM's ChatGPT device-code flow (one request to auth.openai.com) before the network
guard existed; killed at once, reported to the parent; the snapshot and every test now run under the guard.

Gates (final code): `uv run pytest server -q` 1230 passed (new: 21 generator/connect/route, 18 plugin snapshot +
base-URL + strategy, 2 catalog runtime); ruff, format, mypy clean; `npm test --prefix server/web` 33 passed;
`npx playwright test -c e2e` (client/) 29 passed, 40 theme duplicates skipped (new: 3 Connect sheet tests + axe in 3
themes); L2 on slot 1 with the accounts overlay: `tests/integration/test_generated_providers.py` 1 passed; slot 1
brought down with `-v`, `docker image prune -f`. `openspec validate build-keyconnect-gateway --strict` valid.
