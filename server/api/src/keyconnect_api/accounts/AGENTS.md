# accounts (WP-accounts)

Subscription and API-key accounts: provider definitions as data, server-run OAuth, token crypto, refresh,
deployment writes, redis-kc mirror (specs subscription-accounts, quota; D6).

| File | Purpose |
|---|---|
| `__init__.py` | Package marker. |
| `providers/*.json` | One versioned definition per v1 provider (camelCase; `unverified` lists fields not checked live); `deployment.modelInfo` = LiteLLM capability flags (`supports_reasoning` on kimi, zai_glm, copilot: their `openai/*`/`anthropic/*` ids lack a cost-map entry). |
| `allowlist.py` | Per-account model allow-list: `parse` (prefixed ids + aliases of dated ids), `catalog(prefix)` fallback for providers without a list (served map), `initial` at connect (routable at once), `check` (ETag; writes `models`, `kc:acct:*:models`, one `/model/update` of `kc_models` only on change; failure keeps the list), `check_due` (hourly + per-account jitter, runner tick). |
| `definitions.py` | `Definition` model, `shipped()`, `sync_to_db`, `active(session, id)` (highest active DB version, else shipped; memoises `quota.headers`), `quota_headers(id)` (sync, for the mirror), `offered()`, `V1_*` closed list. |
| `crypto.py` | `KeyRing` AES-256-GCM `seal/open(_json)`, `from_settings`, `new_key_spec`. |
| `oauth.py` | PKCE, state hash, `authorize_url`, `check_redirect` (loopback rules), `classify`, `ProviderClient` (code exchange, refresh, device start/poll, Copilot exchange, `account_id`) through `outbound.fetch` (hosts = `provider_hosts(d)`, https, public IPs pinned, no redirects, 30 s, 5 MB); `api_base_allowed` (Copilot exchange base on `apiBaseHosts`). |
| `deployments.py` | Wildcard deployment bodies (`new_body` merges the definition's `modelInfo` flags, `token_body`, `state_body`, `model_info`) and logged `/model/new|update|delete`. |
| `service.py` | `Deps` (sessions, redis, LiteLLM, provider client, key ring, clock, refresh slots); `get()`/`set_deps()`; provider client's test-only private hosts (`KEYCONNECT_TEST_OUTBOUND_PRIVATE_HOSTS`, only with the test clock). |
| `store.py` | `group_rules`, `provider_highest`, `mirror` to `kc:acct:*` (incl. `quota_headers` kind, absent = none) / group set / `kc:deploy:*` (skips `token_expires_ms` while the deployment is unsynced), `load`, `default_limit`. |
| `logins.py` | `start`, `status` (reopen URL), `cancel`, `finish_redirect`, device `poll_once`/`run_device_login`/`spawn_device_poller`, `complete` (duplicate check, re-login), `create_account`, `connect_api_key`, `validate_money`.; `start(use_device_code)` = device-code fallback of a browser login (`deviceCodeFallback`, needs `device`). |
| `schedule.py` | Pure timing rules: 80% due, keep-alive interval + jitter, backoff, refresh failing, expiring soon, disabled-owner keep-alive. |
| `refresh.py` | `refresh_account` (row lock 10 s, re-read, pending pair, error classes, push token), `evaluate_failing`, `check_expiry`, `push_unsynced(_due)` (failed token writes, backoff, failing at the held token's expiry), frozen `request_refresh`; `notify_status` (`account.changed` to the owner and every group member). |
| `credentials.py` | Frozen `credential_for(account_id)` -> `Credential` for keyconnect-api's own provider calls (count_tokens). |
| `disconnect.py` | `disconnect` (unroutable at once, then `sharing.account_gone` under the row lock: gifts end, asks close, queues + redis re-mirror, events; audit), `/model/delete` then credentials; failed delete retried 30 s doubling to 15 min (`retry_due`, state on the credential row), `pending`. |
| `views.py` | Read models for the routes: `own` (windows, left %, limit bounds, gifts given) and `group` (group scope); never touches credentials.; window `known: false` when its snapshot is older than min(2 window lengths, 2 h) (`quota.stale`). |
| `runner.py` | Background service (`start`/`stop` in `services.py`): definitions to DB, `recover` pending pairs, `tick` (due refreshes: 80% in use via `kc:active`, keep-alive with disabled-owner cutoff, backoff; expired-while-failing; unsynced writes; disconnect deletes; usage polls; hourly expiry check). |
| `quota.py` | Window snapshots: `parse_usage` (usage bodies `anthropic`/`wham`/`copilot`), `persist` (snapshot rows only, older observation never replaces newer), `record` (`quota_snapshots` + `Ledger.observe_window`), `poll` (failure leaves snapshots), `poll_due` (shared percent-plan accounts with unknown usage, 15 min each via `kc:api:job:quotapoll:*`), `stale`.; `usage_flips` (each runner tick: shared accounts whose usage turned known <-> unknown get one `account.changed` with `usage_known` to owner + group; last state `kc:api:usage_known:<id>`, SET GET once across replicas) |
| `signals.py` | Handlers on `gateway.signals` (registered by `runner.start`): `refresh` -> `refresh.request_refresh`, `window` -> `quota.persist` (header snapshot, observed at the signal ts); bad/deleted account dropped. |
