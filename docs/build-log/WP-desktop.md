# WP-desktop build log

## Done (ticked)
12.2, 12.4, 12.5, 12.7, 12.8, 12.12, 12.15, 12.17, 12.18, 12.19, 12.20, 12.22, 12.23, 12.26, 12.27, 12.29, 12.33,
12.34, 12.36, 12.37, 12.40, 12.41, 12.44, 12.47, 12.51, 12.57, 12.58, 12.60, 12.63, 12.69, 10.31, 10.68.
Run 2: 10.30, 12.9, 12.30, 12.49, 12.56, 12.62, 12.66, 12.67, 12.75.

Tests: 35 cargo L1 tests (`rules.rs` 16, `api_client.rs` 6, `flows.rs` 8, `session.rs` 4, `smoke.rs` 1) plus the
ignored `codegen.rs` (CI runs it with `--ignored`); 12 Playwright view checks (`client/e2e`, 14 runs over 3 themes);
16 L2 tests (`tests/integration/test_desktop_signin.py` 12, `test_desktop_loopback.py` 4).
Startup smoke: the debug binary starts and stays up (macOS).

L2 harness (run 2): `client/src-tauri/examples/l2_driver.rs` runs the app's Rust flows (`session`, `tokens`, `api`,
`login::provider_login`) as JSON-line commands; `tests/integration/desktop_kit.py` builds it (`cargo build --example
l2_driver`, so CI's integration job needs cargo), plays the app's server with `CaptureProxy` (records requests,
`down()`/`up()`, `short_tokens`, `stubs`), scripts the Keycloak login page and reads offline sessions via the admin API.
New L2 tests extend these two modules or add `test_desktop_<area>.py` on the same kit.

## In progress / not ticked
- 12.1 shell is built (tray, popover placement at the icon, Linux menu with "Open KeyConnect", hide on blur,
  autostart, strict CSP, bundled view). Not ticked until the manual check 12.55 on the three OSes.
- 12.3 flows are built (wizard, PKCE sign-in with `offline_access`, keychain, device label via `PUT /api/app/device`,
  config check, deep link with confirm/switch, SSE + polling, accounts, asks, provider connect with loopback,
  updates). Its L2 tests need the real routes (all `/api/app/*` and `/api/public/config` answer 501 in wave 2).

## Next, in order
1. Blocked on routes still answering 501 at the end of run 2 (check `grep -c "raise not_implemented"
   server/api/src/keyconnect_api/routes/app/*.py`):
   - `/api/app/accounts`, `/api/app/logins*`, `/api/app/providers` (WP-accounts): 12.10, 12.16, 12.28, 12.31,
     12.32, 12.48, 12.50; then drop the `/api/app/logins*` stubs in `test_desktop_loopback.py` (12.30, 12.49 run
     against the real routes, needs a provider definition whose loopback port is free).
   - `/api/web/devices` (WP-websec, `routes/web/me.py`): 12.11, 12.42 (`PUT /api/app/device` already works).
   - `/api/app/events` (WP-sharing): 12.13, 12.14, 12.43, 12.52-12.54, 12.68, 12.74 (add an `events` command to the
     driver over `events::run`; `CaptureProxy` can drop/hold the stream to fake heartbeat loss).
   - sharing routes (WP-sharing): 12.21, 12.24, 12.25, 12.45, 12.46, 12.59, 12.70-12.72.
   - 12.38: needs `/api/app/accounts` and three app versions. The app version is `CARGO_PKG_VERSION` (0.0.0);
     options: driver flag that overrides `X-KeyConnect-App` (test-only), or build-time `KC_APP_VERSION`. Server
     `KEYCONNECT_MIN_APP_VERSION` is not passed through `ops/compose.yaml` yet (append-only env line, WP-release
     file) and a restart would disturb other tests; `CaptureProxy` can rewrite `/api/public/config` instead.
   - 12.35, 12.73 (updater): need the signed update manifest (WP-release signing key).
2. 12.65 (switch server): the switch is shell glue (`answer_link` -> shell `sign_out` -> wizard -> `sign_in`). Either
   move the sequence into `session.rs` and drive it, or mirror it in the driver (`link`/`answer_link`) and test
   "no: 0 requests to B; yes: 0 offline sessions at A, authorize URL at B's issuer" with two `CaptureProxy`s.
3. CI items: 12.6 (`strings` scan of release binaries; note `loopback.rs` legitimately contains
   `http://localhost:`, so scan for the CI stack domain only if it is not `localhost`), 12.39 (release workflow,
   WP-release).
2. CI items: 12.6 (`strings` scan of release binaries; the code holds no `example.com` now), 12.39 (release workflow,
   WP-release).
3. Manual: 12.55, 12.61, 12.64.

## Decisions
- API client generation: `build.rs` generates serde types (only schemas reachable from the app's operations) and one
  async method per `/api/app/*`, `/api/public/*`, `/updates/latest.json` operation into `OUT_DIR`. Breaking change
  check = `tests/codegen.rs` (removes `PublicConfig.desktop_client_id`, expects `cargo check` to fail). Enums are
  kept as `String` so additive server values are not breaking.
- The view never holds a token: every `/api/app/*` call from the view goes through the `api` command (`Api::proxy`,
  paths under `/api/app/` only, no query). In a plain browser `bridge.js` uses same-origin `fetch` (tests).
- Issuer check: https and same origin under `/auth/`; plain http is accepted only for a loopback server (dev/test
  stacks). Typed addresses still refuse http.
- Keycloak redirect: `http://127.0.0.1:<ephemeral>/callback` (matches 10.30's loopback list).
- Sharing line joins with ", " (spec G56), not the mockup's " · ". Slider sentence uses the spec text
  ("stay yours unless you give away what you won't use").
- Settings shows the four notification switches (spec: each type switchable in Settings) instead of the mockup's one.
- Theme stored in the settings file and localStorage.
- Notification "Yes, give" answers with the asked amount; the server re-checks room; failure shows "Not enough room
  left to give".
- keyring uses the pure-Rust Secret Service backend (`async-secret-service` + `crypto-rust`): no libdbus in CI.
- Cancelled Keycloak sign-in: the loopback listener keeps answering 404 for 2 minutes (`Loopback::late_404`, F411);
  provider logins on a fixed port close at once so a retry can bind the port again.
- Provider login flow lives in `login::provider_login` (shell keeps only the opener and error-to-JSON mapping).
- Keycloak revokes the offline session when a rotated refresh token is replayed (verified in 12.67, realm
  `revokeRefreshToken` true).
- L2 port for "1455" scenarios is a free port per test (parallel stacks); LAN check uses the host's LAN IP when one
  exists.
- `test_desktop_signin.py` imports `Browser` from WP-websec's `test_websec_bff.py` for the BFF sign-in (12.62).
- `createUpdaterArtifacts` is false and the updater `pubkey` empty: WP-release sets both with the signing key.

## Contract gaps to raise (need other WPs)
- `OwnAccount.windows` has no split (owner / gifts / group); the bar shows one "Used" segment until the server adds
  `owner_pct`, `gifts_pct`, `group_pct` (the view already renders them when present). Additive, WP-sharing/WP-accounts.
- `Provider` has no "supports device code" flag, so the port-busy "Use a code instead" option (12.32) cannot be
  offered for browser providers yet. Additive field needed (WP-accounts).
- Error type for "not enough room": the view maps `keyconnect_no_room` to "Not enough room left to give"; confirm the
  `errors.Code` name with WP-sharing.
- `AppEventType` payload names used for notifications: `asker`/`owner` as Person objects, `account_label`, `amount`,
  `unit`, `room_ok`, `queue_position`, `window_label` (events.py comments list fewer; WP-sharing to include them).

## Mocks to replace
- `test_desktop_loopback.py`: `CaptureProxy.stubs` answer `POST /api/app/logins`, `POST /api/app/logins/l1/redirect`,
  `DELETE /api/app/logins/l1` with the frozen OpenAPI shapes until WP-accounts lands them.

## Known failures
None in WP-desktop paths. `uv run ruff check server tests` reports 4 findings in WP-accounts / WP-websec in-flight
files (accounts/logins.py, security/sessions.py, unit/accounts). A slot whose Keycloak volume predates the current
realm export gives 401/503 on web sign-in: `ops/test-stack.sh <N> down -v` and up again.
