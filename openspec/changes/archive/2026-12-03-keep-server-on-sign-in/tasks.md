# Tasks

Commands from the repo root: `cargo test --manifest-path client/src-tauri/Cargo.toml` + `cargo clippy
--manifest-path client/src-tauri/Cargo.toml --all-targets -- -D warnings` (L1 desktop),
`npm run test:ui --prefix client` (desktop view + generated model, dark/light/contrast), L2 on a test stack
(`eval "$(ops/test-stack.sh env 1)"; ops/test-stack.sh 1 up -d --wait --build`, then `KC_STACK_UP=1 uv run
pytest tests/integration/<file>`; take the stack down after). Approved screens: `mockups/local-and-accounts/`
(A1, B1, B4, B5).

## 1. Desktop shell (Rust)

- [x] 1.1 Tests first in `client/src-tauri/tests/`: `Settings.onboarded` defaults false; loading a settings file with `setup_done: true` and no `onboarded` yields `onboarded = true`; `finish_setup` sets it; `sign_out` keeps it and clears only `setup_done`. Implement in `settings.rs` / `shell.rs`; `Status` gains `onboarded`. Verify: red, then green.
- [x] 1.2 Tests first: `authorize_url` with `fresh = true` contains `prompt=login`, without it contains no `prompt`; other parameters unchanged. Implement in `oidc.rs`; `sign_in` takes `fresh: bool` (view passes it). Verify: green.
- [x] 1.3 Tests first: after a successful `sign_in` with `onboarded`, `setup_done` is true (app goes to Accounts); without `onboarded` it stays false (wizard continues at Notifications). Implement. Verify: green.
- [x] 1.4 Tests first for the probe decision (pure function over status, body, origin): 200 + config passing `config::check` for `https://kc.localhost:8443` -> origin; issuer on another host, non-200, invalid JSON -> none. Implement `local_server` command (fixed origin, `resolve` pinned to 127.0.0.1/::1, native roots, no cookies, no auth header, redirects off, 2 s timeout), never stores anything. Verify: green.
- [x] 1.5 `security-hardening` pass over 1.2 and 1.4 (what the probe sends, where it can connect, TLS failure paths). Verify: findings fixed or recorded in design.md.

## 2. Desktop view

- [x] 2.1 Tests first in `client/e2e/view.spec.ts` (all themes, axe): with `setup`, not signed in, `server` and `onboarded` the app shows "Sign in to KeyConnect", "kc.localhost", "Your server", Sign in and "Change server", and no step list or address field; without `onboarded` the wizard's Sign in step shows as today. Implement in `app.js`. Verify: red, then green.
- [x] 2.2 Tests first: "Change server" shows the field filled with the stored server, a clear button, the hint text, Continue disabled while the normalized field equals the stored server (also `KC.localhost:8443/x`), enabled for `other.example.org`; Back returns to the sign-in screen with no `check_server` call; Continue calls `check_server` with the typed address. Shared normaliser test vectors with `address.rs`. Implement. Verify: green.
- [x] 2.3 Tests first: Settings shows "Server kc.localhost" under name and email, "Sign in as someone else" ("Same server, this app's settings kept") in that card, Sign out as its own row "Signs Ben out of KeyConnect on this computer", and no host next to Sign out. "Run setup again" opens the Server step with the stored address filled. Implement. Verify: green.
- [x] 2.4 Tests first: "Sign in as someone else" calls `sign_in` with `fresh: true`, shows "Finish in your browser" over Settings with Cancel (Cancel -> `sign_in_cancel`, still signed in as Ben); on success reloads `/api/app/me` and shows Accounts with "Signed in as Priya Raman"; a failure keeps Ben and shows the error. Implement. Verify: green.
- [x] 2.5 Tests first: first-run Server step calls `local_server` once; a returned origin shows "KeyConnect on this computer" / "kc.localhost · certificate trusted" with "Use it" (secondary button, Continue stays primary); "Use it" fills the field and starts nothing; the field stays editable and clearable; null shows no card; not called when a server is stored or a link is pending. Implement. Verify: green.
- [x] 2.6 Extend the generated desktop model (`client/e2e/model/world.ts`, docs/testing.md): factor `session` (signed in / signed out onboarded / first run) and `local` (found / none) with oracles for the sign-in screen, Change server and the A1 card; invariants unchanged. Verify: covering-array test and all rows green.

## 3. Integration

- [x] 3.1 (Done as `test_desktop_keep_server.py::test_sign_in_again_after_sign_out`; `setup_done`/theme/device label are covered by Rust `keep_server.rs`. Found: Keycloak 26.1+ keeps the app's offline session in an attached browser session, so the app's Sign out ends that browser session too; the spec delta and design state it.) L2 driver test (`tests/integration/desktop_kit.py` + `l2_driver.rs`): signed in to the test stack, sign out, then sign in again without `fresh` -> same user, `setup_done` true, theme and device label unchanged, one offline session left at Keycloak. Verify: green on the test stack.
- [x] 3.2 (Keycloak's `prompt=login` page names Ben with "Use a different account"; the test follows it like a user.) L2: sign in as Ben, then `fresh` sign-in as Priya through the driver -> Keycloak shows the login form although Ben's browser session exists; afterwards Ben's offline session is revoked and `/api/app/me` is Priya. Verify: green.
- [x] 3.3 L2 `tests/integration/test_local_trust.py` (web-security "Being local is never trust"): `/v1/chat/completions` without key with `Host: localhost` -> 401 and no fake-provider request; `/api/app/me` with `X-Forwarded-For`/`X-Real-IP: 127.0.0.1` -> 401; admin host with `X-Forwarded-Host: localhost` + `X-Forwarded-For: 127.0.0.1` -> same answer as without. Review every `request.client`, `x-forwarded-*`, `localhost`/`127.0.0.1` use in `server/` and list it in the test docstring. Verify: green.
- [x] 3.4 (macOS: `local_probe_live.rs` with `KC_LOCAL_PROBE=found` finds staging through the OS-trusted CA; an expired Caddy leaf after days of downtime correctly gave none until `ops/staging.sh restart proxy`. The NSPopover cannot be opened from a script, so the card itself is covered by the view tests; Windows/Linux resolution is not checked here, docs/deploy.md gives the hosts-file fallback; manual check stays in the follow-up.) Probe on a real local stack: `ops/staging.sh up` + `ops/staging.sh ca` + OS trust; the built app shows the A1 card; with the CA untrusted it does not. Check macOS here and the Windows and Linux CI runners for `kc.localhost` resolution after "Use it"; note the result in docs/deploy.md section 9. Stop the stack after. Verify: screenshots + doc line.

## 4. Docs and close

- [x] 4.1 `client/AGENTS.md` rows (`settings.rs`, `oidc.rs`, `shell.rs`, `ui/js/app.js`), `tests/integration/AGENTS.md` (new tests), `docs/deploy.md` section 9 (the app offers the local server once its CA is trusted; Windows hosts note if 3.4 needs it). Verify: rows present.
- [x] 4.2 `doubt-driven-review` of the changed "Setup wizard" and "Settings" requirements against shipped behaviour (users mid-setup, rollback to the previous release). Verify: no open findings.
- [x] 4.3 Full gates: cargo test + clippy, `npm run test:ui --prefix client`, `uv run pytest server`, the L2 files above; `openspec validate keep-server-on-sign-in`. Verify: all green.

## Workflow follow-up

- Manual check of the built app on macOS, Windows and Linux: sign out -> one sign-in screen; sign in as someone else; Change server; the A1 card with local staging.
- Archive with spec sync, then tag a release from develop after CI is green.
