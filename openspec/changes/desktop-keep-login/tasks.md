# Tasks

All Rust commands from the repo root: `cargo test --manifest-path client/src-tauri/Cargo.toml` and
`cargo clippy --manifest-path client/src-tauri/Cargo.toml --all-targets -- -D warnings`. Desktop view:
`npx --prefix client playwright test -c client/e2e` (dark, light, contrast projects).

## 1. Settings helpers and the stored-issuer check

- [x] 1.1 Tests first in `tests/rules.rs` (pure): `Settings::remember` fills server, issuer, client id and adds the server to `used_servers` once; `remembered_config` is `Some` only with both values; `forget_server_config` clears issuer and client id and keeps `used_servers`. Then implement in `settings.rs`. Verify: red, then green.
- [x] 1.2 Tests first in `tests/rules.rs`: `config::check_issuer_str(server, issuer)` accepts `https://host/auth/realms/x` on the same origin; refuses another host, another port, plain http (non-loopback), userinfo, a path outside `/auth/`, garbage. Implement by sharing the logic with `check_issuer`. Verify: red, then green; existing `check_issuer` tests unchanged.
- [x] 1.3 `tests/flows.rs`: settings file round trip keeps issuer, client id and `used_servers` after `remember` + save + load. Verify: green.

## 2. Resume decides in `session::resume`

- [x] 2.1 Tests first in `tests/session.rs` with wiremock + `MemoryStore`: (a) remembered valid pair + token → `Resumed`, `remember` is `None`, exactly one `/api/public/config` request; (b) no pair + token + config OK → `Resumed` with `remember` = the config's issuer and client id, one request; (c) no pair + token + server down → `NeedsSignIn`, token still in the store; (d) remembered issuer on another host + config OK → the stored issuer is never contacted (wiremock on that host gets zero requests), `remember` holds the valid pair; (e) config reports another API major → `Mismatch`, token kept; (f) `minAppVersion` above the app → `must_update` true; (g) no token → `NeedsSignIn` with no config request needed to decide; (h) keychain read error (store stub returns `Err`) → `NeedsSignIn` with the keychain notice. Verify: red, then green.
- [x] 2.2 Implement `ResumeOutcome` in `session.rs` and keychain read errors in `tokens.rs` (existing token tests stay green). Verify: 2.1 green, clippy clean.
- [x] 2.3 `shell::resume` persists `remember` under the lock (only if `settings.server` still equals the server), maps `NeedsSignIn`/`Mismatch` to the existing status and messages, shows the keychain notice. Verify: `cargo test` green; manual check in 4.2.

## 3. Sign-in, links and the view

- [x] 3.1 Tests first in `tests/session.rs`: `session::sign_in` with a stored old token revokes it after success (wiremock `/revoke` called once with the old token, not the new one); revoke failure keeps the new session and reports the old token for the retry queue. Implement. Verify: red, then green.
- [x] 3.2 `shell::sign_in` applies `Settings::remember` under a fresh lock only if the server is unchanged; `on_link`/`answer_link` call `forget_server_config` when the server changes; failed revokes go into the existing offline sign-out retry. Verify: `cargo test` + clippy green; update `client/AGENTS.md` rows for `settings.rs`, `session.rs`, `shell.rs`, `tokens.rs`, `config.rs`.
- [x] 3.3 Tests first in `client/e2e/view.spec.ts`: (a) bootstrap status `setup: true` then `kc://status` `setup: false, signed_in: true` → Accounts shown; (b) status `setup: true, signed_in: true` (setup not done) → wizard at Notifications, not Sign in; (c) status `setup: true, signed_in: false` with a server → Sign in step (unchanged); in all three themes. Then change `applyStatus` and the bootstrap in `client/ui/js/app.js`; status gains `signed_in` in `shell.rs`. Verify: red, then green in dark, light and contrast.

## 4. End to end on this Mac

- [x] 4.1 (Automated instead of by hand on staging: `tests/integration/test_desktop_keep_login.py` on the real Keycloak of the test stack: second sign-in leaves one offline session that still refreshes, start without remembered values resumes with one config read, remembered issuer on another host gets no request.) Build and install the desktop app, sign out, set up through "Open in app" on staging, quit and start again. Verify: signed in without a sign-in step; `settings.json` holds issuer, client id and the server in `used_servers`; Keycloak shows one offline session for the user (the replaced one revoked).
- [x] 4.2 (Covered by 2.1 (b), (c) and the L2 test above.) Restore the pre-fix `settings.json` (issuer and client id null) with the keychain session, start the fixed app with staging up. Verify: signed in without sign-in, values filled. Repeat with staging stopped: sign-in step shown, token kept; start again with staging up: signed in without sign-in.
- [x] 4.3 Full L1: `cargo test`, clippy `--all-targets -D warnings`, desktop view suite in all three themes, `uv run pytest server` unaffected. Verify: all green before commit; CI green on push.

## 5. Start at login and popover placement

- [x] 5.1 Tests first in `tests/placement.rs`: `open_at_start` false for any `--background` start, true for a user start while setup is unfinished or on first run, false otherwise; `icon_placed` needs a size and a position away from the origin. `tests/rules.rs`: `tray::tooltip` reads "KeyConnect: sign in needed" when signed out. Verify: red, then green.
- [x] 5.2 `shell.rs`: start decision through `open_at_start`; `show_placed` (waits for `tray.rect()`, macOS shows nothing if the icon is never placed) for start, links and ended sessions; tooltip from `tray::tooltip`. Verify: `cargo test`, clippy clean.
- [x] 5.3 On this Mac: start the bundle with `--background` and no session: no popover. Start it by hand: the popover opens under the menu-bar icon with the arrow on it, on Sign in with the keychain notice (after denying the keychain prompt of the rebuilt binary).
