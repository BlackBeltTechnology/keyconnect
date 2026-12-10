# Tasks

## 1. Gate: Keycloak behaviour

- [x] 1.1 L2 spike on the test stack: add a `browser_login` variant to `tests/integration/desktop_kit.py` that keeps one cookie jar across sign-ins (a real browser with an SSO session); then Ben signs in (offline_access); in the same browser a `prompt=login` sign-in as Priya completes; check Ben's offline session is still valid (refresh succeeds) and Priya's exists. Record the result in design.md Risks. Verify: test green; if Ben's session ends, stop and re-plan with the user before group 2.

## 2. Accounts, tokens and migration (Rust)

- [x] 2.1 Tests first in `settings.rs`: `accounts_v`, `active`, `accounts` (local id -> `Account { server, user_id, issuer, client_id, name, last_event_id, last_used_at }`), legacy fields `server`/`issuer`/`client_id`/`last_event_id` kept intact before conversion by every save and mirrored from the active account after; unparseable file moved to `settings.json.bad` with a notice; ordering by `last_used_at`; remove keeps `server`; `pending_revokes` list. Implement, drop `forget_server_config`/single-server fields. Verify: `cargo test` green.
- [x] 2.2 Tests first in `tokens.rs`/`session.rs` (memory store): `TokenPool` hands out one `Tokens` per account on `refresh@<id>`; concurrent users of one account (screen, notification action, pending revoke) refresh once; `keep()` after a refresh writes only that key; two accounts on one server and on two servers never cross; a new sign-in persists only after `user_id` is known; same `(server, user_id)` replaces and revokes the old session; a row with unknown user is filled by its sign-in; the new token is recorded as a pending revoke right after the code exchange (cancel/quit before `/api/app/me` -> revoked at next start); `/api/app/me` failure (network, 401) fails the sign-in and revokes, 426 shows must-update; a filled row that matches another row merges. Change `resume`/`sign_in` signatures. Verify: green.
- [x] 2.3 Tests first for migration (design "Migration Plan" 1-5): legacy signed-in, offline first start, crash after step 1, failed keychain write, failed legacy delete, unreadable keychain, legacy signed-out, Linux without secret service (tokens in `Tokens` state only), Sign out then restart (no account re-created), downgrade + re-upgrade; second load is a no-op; a `save` from any shell path during startup keeps the account. Implement. Verify: green.
- [x] 2.4 (Three cross-model doubt cycles on the implementation (`doubt-reviewer`, `@propose-review-1`); fixes in code, accepted residuals in design.md Risks.) `doubt-driven-review` of 2.1-2.3 (partial failure, downgrade, every `Settings::save` call site in `shell.rs`). Verify: findings fixed or recorded in design.md.

## 3. Session flows (Rust)

- [x] 3.1 (Done in `shell.rs` `connect_account`/`check_account` (refresh before activate, must-update and refused keep the current account); covered by L2 `test_desktop_remember_accounts.py` through the driver's `switch` and by the view tests; the Tauri shell itself has no L1 harness.) Tests first: `switch(id)` checks the account's remembered issuer/client id like at start, resumes first, activates only on success (also offline with valid values); refused -> token forgotten, row "Sign in", sign-in started, current stays; `Mismatch`/must-update -> current stays, message shown; previous account never revoked. Verify: green.
- [x] 3.2 Tests first: `check_server`/wizard Server step write nothing to settings until a sign-in counts (cancel or quit -> server, issuer, `used_servers` unchanged); `add_account(server?)` and row sign-ins = fresh sign-in; current stays active until stored; cancel/failure keep it; wizard and "Open in app" sign-ins use the same persist rule; discovery checked against the target account's server. Replace the `fresh` someone-else path (`app.js` action `someone-else`). Verify: green.
- [x] 3.3 Tests first (design 5): `sign_out` pending-revoke order (0)-(d) with a crash injected after each step; retry checks the issuer, writes the rotated token back before use, calls `/api/app/signout` then the Keycloak revoke, a refused refresh ends the retry, works offline and across a restart, gives up after 30 days; two pending revokes for one account do not overwrite each other; without a secret service they run only while the app runs; `remove_account` only for "Sign in" rows and deletes at once. Verify: green.
- [x] 3.4 Tests first (`shell.rs` deep link): link while active -> "Switch to <host>?" with the account there, a list when several, or sign-in when none; a used server with no account -> sign-in without "Connect to" ("Second link to a used server"); link while no account is active -> switch without prompt to a remembered valid account; link for the active server -> no prompt. Verify: green.
- [x] 3.5 (Done with a connection generation instead of the account id alone: a replaced connection of the same account is ignored too; the fake-SSE two-account Rust test is not written, the shell has no L1 harness; `Settings::on_event` per-account cursor is unit-tested.) Tests first: events task tagged with its account id; an event arriving during a switch advances only its own account's cursor and raises no notification or footer change; an event for a removed account is dropped; a notification action uses its own account's token and server (fake SSE server, two accounts). Verify: green.
- [x] 3.6 Tests first: "Signed-in app resumes at start" (including "Setup not finished before quitting"), "Remembered sign-in values are checked at start" (all four scenarios, per account), "When the app asks to sign in again" (refused refresh at start keeps the account showing "Sign in"; keychain unreadable notice) and Linux without secret service (accounts listed, all "Sign in"). Verify: green.
- [x] 3.7 (Covered by the same three review cycles, security contract clause 2.) `security-hardening` pass over groups 2-3 (token-to-account binding, `user_id` source, pending-revoke issuer check, secrets only in the keychain, display-only name/host; name and user id in the settings file are same-user PII like today's server, file permissions unchanged). Verify: findings fixed or recorded in design.md.

## 4. Desktop view

- [x] 4.1 Tests first in `client/e2e/view.spec.ts` (all themes, axe), mockup A1/A1b: Settings card = group line, account rows (name, host as small text, first checked, "Sign in" badge with icon), Add account, Sign out; no "Sign in as someone else", "Change server" or separate Sign out section. Row tap calls `switch`. Implement in `app.js`. Verify: red, then green.
- [x] 4.2 Tests first, A2/A2b: Add account with host as small text, Back, Sign in; "Other server" reveals the Server field, Sign in disabled while empty. Verify: green.
- [x] 4.3 Tests first, A3/A3b: signed-out screen lists accounts by last use (no check) + Add account; with none, host as small text, Sign in, "Other server". Verify: green.
- [x] 4.4 Tests first, A5: "Finish in your browser" for an account showing "Sign in" has Cancel and "Remove account"; Remove calls `remove_account`. Verify: green.
- [x] 4.5 Tests first, A4: switch prompt without step list, account row (several: a list), No / Switch; a row whose name is unknown shows "Your account". Verify: green.
- [x] 4.6 Desktop model: remove `change`/`someone_else` from `SETUP_FACTORS.session` and `SetupExpect` (`client/e2e/model/world.ts`), add factor `accounts`, regenerate `model.spec.ts`, update docs/testing.md with factor `accounts` (one / two servers / two people on one server; other session valid / ended). Verify: covering-array rows green.

## 5. Integration

- [x] 5.1 Rewrite tests that encode the removed behaviour: `tests/integration/test_desktop_switch.py` (A keeps its offline session after a switch), `tests/integration/test_desktop_keep_server.py` (someone-else -> Add account keeps Ben), `client/src-tauri/tests/keep_server.rs`. Verify: green.
- [x] 5.2 L2: Ben, Add account as Priya on the same server, switch back to Ben without browser sign-in, two offline sessions at Keycloak; Sign out Priya -> only hers revoked. Verify: green; stack torn down.
- [x] 5.3 L2 two servers (two slots): switch A -> B -> A without browser sign-in; Sign out on B while B is stopped, quit, start B and the app -> B's session revoked. Verify: green; both slots torn down.
- [x] 5.4 (The upgrade cases are Rust tests in `tests/accounts.rs` (online, offline, locked keychain, failed write/save, downgrade + re-upgrade): the L2 driver has no settings file. The realm value (30 days) is asserted in L2 `test_realm_offline_session_idle_timeout`.) L2 upgrade: previous-release settings + legacy keychain key, online and offline first start -> one account, cursor kept. Assert the realm's effective offline session idle timeout and record it in design.md. Verify: green.

## 6. Docs and close

- [x] 6.1 `client/AGENTS.md` rows (`settings.rs`, `tokens.rs`, `session.rs`, `shell.rs`, `oidc.rs`, `ui/js/app.js`), `tests/integration/AGENTS.md`, user docs on accounts. Verify: rows present.
- [x] 6.2 Full gates: cargo test + clippy, `npm run test:ui --prefix client`, the L2 files above, `openspec validate desktop-remember-servers --strict`. Verify: all green.

## Workflow follow-up

- Manual check on macOS, Windows and Linux: two people on one server, two servers, switch both ways, Sign out and Remove account, update from the previous release (online and offline).
- Archive with spec sync after review.
