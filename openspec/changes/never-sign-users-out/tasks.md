# Tasks

TDD: every task writes its test first and sees it fail before the fix.

## 1. Investigation

- [x] 1.1 Every desktop sign-out path, every server-side end of an offline session, every automatic provider disconnect and the provider refresh timing, with file:line evidence. Verify: findings tables in `proposal.md`.

## 2. Desktop: sign out only when the session is gone

- [x] 2.1 `oidc.rs`: only `invalid_grant` is `Refused`; other 400/401 and non-JSON bodies are `Network`. Test first (wiremock token endpoint: `invalid_grant`, `invalid_client`, 401 HTML page, 503). Verify: `cargo test --test session`. Done: `tests/never_sign_out.rs` `only_invalid_grant_is_a_refusal`, `transient_keycloak_error_keeps_the_stored_session` (red on the old `oidc.rs`: 2 failed, then green).
- [x] 2.2 `tokens.rs`: wall-clock expiry next to the monotonic one; `renew(rejected)` and `refresh_now()`. Test first (an expired wall-clock deadline refreshes; concurrent renews refresh once). Verify: `cargo test`. Done: `access_token_needs_both_clocks`, `burst_of_401s_costs_one_refresh`, `refresh_now_refreshes_a_valid_session` (compile-red, then green).
- [x] 2.3 `api/mod.rs` + `events.rs`: a 401 renews once and repeats; `invalid_grant` -> `SignedOut`; a second 401 is transient. Tests first (call, stream, poll and `/me` after `session.revoked`, each with refresh ok / `invalid_grant`). Verify: `cargo test --test flows --test api_client`. Done: `server_401_renews_and_repeats`, `server_401_with_a_gone_session_signs_out`, `repeated_401_with_a_live_session_is_transient` (no revoke); `flows.rs` `stream_401_renews_the_token_and_reconnects`, `stream_closed_by_the_server_signs_out_only_when_the_session_is_gone` now needs `invalid_grant`.
- [x] 2.4 `shell.rs`: `forget_session` comment and behaviour follow 2.3 (no revoke of a live session). Done: comment and behaviour; `SignedOut` reaches it only after `invalid_grant`.
- [x] 2.5 `keepalive.rs` (pure `due` rule, 12 h, hourly check) + shell task refreshing every remembered account at start and when due; `invalid_grant` marks "Sign in". Test first for the rule. Verify: `cargo test --test rules`. Done: `keepalive.rs`, `keepalive_due_every_twelve_hours`; `shell.rs` `start_keepalive`/`keepalive_pass`/`session_gone`.
- [x] 2.6 Start retry: keychain unreadable or server unreachable without remembered values retries 5 s doubling to 5 min; footer "Reconnecting…"; keychain notice text. Test first for the backoff rule and the notice (view test). Verify: `cargo test`, `npm run test:ui --prefix client`. Done: `start_retry_backs_off_to_five_minutes`; `shell.rs` `start_retry`, `retrying` footer; notice text in `view.spec.ts`. `cargo test` 144 passed, 1 ignored; `npm run test:ui` 286 passed, 128 skipped.
- [x] 2.7 `cargo clippy --all-targets -- -D warnings`, `cargo fmt --check`. Done: clippy clean, fmt clean. Also fixed the pre-existing `api_client.rs` compile error (`sharing_enabled: Some(true)` after the openapi change).

## 3. Realm

- [x] 3.1 `offlineSessionIdleTimeout` 7776000, `offlineSessionMaxLifespanEnabled` false in `ops/keycloak/realm/keyconnect-realm.json` and the realm-sync copy. Test first: `server/api/tests/unit/test_release_realm.py`; L2 `test_websec_stack.py`, `test_sync_realm.py`. Verify: `uv run pytest server/api/tests/unit/test_release_realm.py`. Done: red then green (9 passed); L2 slot 5: realm checks in `test_websec_stack.py`, `test_sync_realm.py`, `test_desktop_remember_accounts.py` (was 30 days) pass.

## 4. Server: no automatic disconnect

- [x] 4.1 Reconcile: a missing deployment after an ok write is recreated and paused by an admin, never "removed". Test first (unit, fake LiteLLM). Verify: `uv run pytest server`. Done: `test_sync_deployments.py` (unit) red then 14 passed; L2 `test_sync_deployments.py`, `test_sync_tenancy.py` (X139), `test_accounts_disconnect.py` (6.38) rewritten and pass on slot 5.
- [x] 4.2 Keep-alive continues for a suspended owner. Test first (schedule/runner unit). Verify: `uv run pytest server`. Done: `test_accounts_runner.py` (31 days suspended still refreshed), `test_accounts_schedule.py`; `keepalive_allowed` and `DISABLED_KEEPALIVE_S` removed.
- [x] 4.3 Pin: a long run of 503 refreshes stays "refresh failing", never "needs login"; disconnect is reached only from the owner and group admin routes; no migration deletes accounts. Verify: `uv run pytest server`. Done: `test_three_days_of_failed_refreshes_stay_refresh_failing_never_needs_login`; `test_accounts_no_auto_disconnect.py` (red against the old reconcile). `uv run pytest server ops/deploy` 2232 passed, 2 skipped.

## 5. L2 on a test stack

- [x] 5.1 `tests/integration/test_desktop_never_signs_out.py`: a desktop session made before a Keycloak restart and before `deploy.sh upgrade` still refreshes and calls `/api/app/me`; its offline session id is unchanged. Verify: slot 5, `KC_STACK_UP=1 uv run pytest tests/integration/test_desktop_never_signs_out.py`, then the realm value checks. Done: slot 5, 2 passed (375 s). Same-version upgrade: Keycloak is restarted by the restart test; the upgrade re-ran backup, realm-sync and verify.

## 6. Specs, docs, records

- [x] 6.1 Docs: `docs/members/desktop-app.md` (when the app asks to sign in), `docs/deploy.md` (offline sessions across upgrade/restore). Verify: `ops/docs-impact.py` exits 0, `uv run pytest tests/release/test_docs_site.py`. Done: `docs/members/desktop-app.md` "Staying signed in" + refresh failing; `docs/deploy.md` restore note + "Desktop sessions across upgrades"; `docs/admins/litellm.md` table row. `ops/docs-impact.py f263e0d --reviewed docs/admins/index.md docs/get-started/first-admin.md docs/passkeys.md` exit 0; `test_docs_site.py` 4 passed.
- [x] 6.2 `AGENTS.md` rows for every changed file. `openspec validate never-sign-users-out --strict`. Done: rows in `client/AGENTS.md`, `server/api/.../accounts`, `litellm_admin`, unit test dirs, `tests/integration/AGENTS.md`, `docs/AGENTS.md`; validate --strict passes.

## 7. Waits for the user

- [x] 7.1 Decide refresh-token rotation. User decision: keep rotation with `refreshTokenMaxReuse` 1, so a lost refresh answer or a failed keychain save is retried once with the old token; a further reuse gets `invalid_grant`. A Keycloak restore can still sign people out (documented). Evidence: realm JSON, `test_release_realm.py::test_refresh_tokens_rotate_with_one_reuse` (fails on 0), web-security delta "Refresh tokens rotate and refresh single-flight".
- [x] 7.2 L2 `test_websec_bff.py::test_refresh_token_reuse_allowed_once_then_the_session_ends` and `test_websec_stack.py::test_realm_session_values_are_fixed` on a stack (run at the gate). Done: gate run of 2026-12-28 on slot 1 (647a94b), both files passed.
