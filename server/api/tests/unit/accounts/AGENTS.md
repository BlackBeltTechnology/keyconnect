# server/api/tests/unit/accounts (WP-accounts)

L1 tests for accounts. Postgres via Docker (skipped without it), fakeredis, fake OAuth (`tests/integration/fake_oauth.py` over ASGI), fake LiteLLM.

| File | Purpose |
|---|---|
| `conftest.py` | `fake_oauth`, `provider`, `ring`, `pg_base_url`/`pg_url`/`sessions`, `FakeLiteLLM` (`deployments`, `calls`, `fail[path]`), fake `clock`, wired `deps` (users ben/priya in platform, ana in data; also sets sharing's service deps, drains its after-commit hooks). |; `FakeLiteLLM.health` answers `/health/test_connection`.
| `test_accounts_providers.py` | One contract test per provider (suite fails without one), copilot native vs fallback, custom provider only where LiteLLM lacks one, `supports_reasoning` on kimi/zai_glm/copilot deployments only. |
| `test_accounts_generated.py` | Generated definitions on the pinned snapshot (136 = 11 + 125, skips, precedence, `gemini_api`, fields, straightforward, purity), `sync_generated` / `offered`, connect (one key, Bedrock, Vertex JSON, SageMaker endpoint, base-URL policy, credential check, entered endpoint's `/models`), `/api/app/providers`. |
| `fixtures/litellm_providers.json` | Pinned `keyconnect_plugin.providers.snapshot` of LiteLLM 1.109.1 (written with the network blocked). |
| `fixtures/models_dev_providers.json` | models.dev provider fixture (shape of `api.json`, hand-made; no real fetch). |
| `test_accounts_oauth.py` | Loopback redirect rules, PKCE, error classes, 5 MB cap. |
| `test_accounts_ssrf.py` | Security review 14.2 M4: provider calls through the outbound guard (private address refused before connecting, pinned IP + SNI, no redirects, form body, foreign host refused), https-only definition URLs, Copilot exchange `api_base` on `apiBaseHosts`, test-only private hosts. |
| `test_accounts_schedule.py` | Timing rules (80%, keep-alive, jitter, backoff, failing, expiring soon, disabled owner). |
| `test_accounts_logins.py` | Logins: closed list, TTL, 3 pending, PKCE, reopen, loopback, duplicates + 429, parallel replay, budgets, fees from older apps ignored, mirror, defaults, device code, Google account chooser. |
| `test_accounts_refresh.py` | Refresh: single flight, lock timeout drop, burst, pending pair, error classes, Copilot exchange, definition v2, failing state, notices (group members hear needs_login and its end, 6.41), unsynced deployment. |
| `test_accounts_credentials.py` | `credential_for`. |
| `test_accounts_disconnect.py` | Disconnect: ties end via `sharing.account_gone` (events, redis gift gone), delete before credentials, backoff 30/60/120 s, owner only. |
| `test_accounts_routes.py` | `/api/app/providers|accounts|logins` and `/api/web/accounts` over ASGI with the principal overridden: no token in bodies, reopen URL, group scope, 403 without group; rename and plan fee PATCH, plan/fee/email in own accounts (email never in web), no `default_fee_usd`. |
| `test_accounts_group.py` | Group accounts (D24): connect scope (403 other group / member), owner None + `managed_by` + 100% shared + mirror + `kc_managed`, rename/disconnect/re-login scope, expiry ladder to group admins; `groupaccounts` service (add/list/update/pause/delete, personal 404, logins and re-login). See change: group-admins-and-admin-plugin. |
| `test_accounts_runner.py` | Runner: 80% in use vs idle, keep-alive and disabled-owner cutoff, startup pending-pair recovery, expired while failing, usage poll on tick. |
| `test_accounts_allowlist.py` | Allow-list: parse/aliases, connect-time list (routable at once, `kc_models`), hourly check writes only on change (304 = none), failure keeps the list, catalog fallback (no list endpoint, failed list at connect). |
| `test_accounts_quota.py` | Usage formats (Claude, ChatGPT wham, Copilot monthly), malformed bodies, record to DB + `kc:win:*`, poll failure keeps snapshot, 15-min polling of shared unknown-usage accounts, every active account polled every 15 min + jitter (pure `poll_wanted`/jitter tests run without Docker), idle to waited, needs_login skipped, poll is not use, freshness bound, mirror `quota_headers`. |
| `test_accounts_signals.py` | Signal handlers: refresh ask -> background refresh (non-UUID dropped), window signal -> snapshot row only (no redis write), registration. |
| `test_accounts_naming.py` | Account names: defaults "Claude", "Claude 2", chosen names, rename rules, `kc_label`, same-identity answers per provider (sign-out vs account-chooser hint). |
| `test_accounts_second_account.py` | Second account per login kind (Claude, ChatGPT, Gemini browser; Copilot, Kimi device; API key): "<Provider> 2", same identity named with the returned email/login (Docker-free: message, `identity`/`who_in`/`profile_email`); email stored at connect, filled by an own duplicate, backfilled on refresh (answer or profile). |
| `test_accounts_plans.py` | Plan fee from the detected plan: Claude profile, ChatGPT claim, Gemini tier, unknown and failed detection, older app fee ignored, owner fee wins until cleared, re-read on sign-in, backfill of the prefilled default, documented price tables. |
| `test_group_accounts_web.py` | Group account browser routes (9.10): connect/list/rename/limit/pause/resume/disconnect audited "web (group admin)", 403 member/other-group admin/realm admin (refused row with the account's group), personal 404, providers (`sign_in` paste/device/api_key), Claude paste-the-address with `terms_confirmed`, Copilot device code, relogin listed first, `ga_write`. See change: group-admins-and-admin-plugin. |
