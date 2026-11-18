# WP-desktop build log

## Done (ticked)
12.2, 12.4, 12.5, 12.7, 12.8, 12.12, 12.15, 12.17, 12.18, 12.19, 12.20, 12.22, 12.23, 12.26, 12.27, 12.29, 12.33,
12.34, 12.36, 12.37, 12.40, 12.41, 12.44, 12.47, 12.51, 12.57, 12.58, 12.60, 12.63, 12.69, 10.31, 10.68.
Run 2: 10.30, 12.9, 12.30, 12.49, 12.56, 12.62, 12.66, 12.67, 12.75.
Run 3: 12.6, 12.10, 12.11, 12.13, 12.14, 12.21, 12.24, 12.28, 12.31, 12.38, 12.42, 12.43, 12.45, 12.46, 12.48, 12.50,
12.52, 12.53, 12.54, 12.59, 12.65, 12.68, 12.70, 12.71, 12.72, 12.74.

Tests: 37 cargo L1 tests (`flows.rs` now 10) plus the ignored `codegen.rs`; 14 Playwright view checks (`client/e2e`,
16 runs over 3 themes); 47 L2 tests: `test_desktop_signin.py` 12, `test_desktop_loopback.py` 4,
`test_desktop_accounts.py` 16, `test_desktop_sharing.py` 6, `test_desktop_events.py` 7 (one runs 12 minutes:
real 30/60/90 s timing), `test_desktop_switch.py` 2. All green on slot 6 (stack with
`tests/integration/accounts_compose.yaml` for the fake OAuth server; without it the connect/device-code tests skip).

L2 harness: `client/src-tauri/examples/l2_driver.rs` (commands: `discover`, `sign_in` with `label` or
`os_name`/`setting`, `cancel`, `provider_login`, `access`, `call {method, path, body}`, `stored`, `sign_out`,
`events {last_id, silence_ms, poll_ms, tick_ms}` / `events_stop`, `label_ok`, `restart` (= `session::resume`),
`link` / `answer_link {yes, via}`); HTTP errors carry the server's `message`. `tests/integration/desktop_kit.py`:
`build_driver(version)` stamps `KC_APP_VERSION`; `CaptureProxy` relays the event stream chunk by chunk
(`sse_block`, `sse_mute(s)`, `sse_kill()`, `heartbeats`, `polls()`, `streams()`, request time `t`). People in groups
come from WP-sharing's `test_sharing_api.people`; event rows are written in the api container
(`test_desktop_events.PY`) and woken through redis-kc.

## In progress / not ticked
- 12.1 shell is built (tray, popover placement, Linux menu, hide on blur, autostart, strict CSP, bundled view). Not
  ticked until the manual check 12.55 on the three OSes.
- 12.3 flows are built and now L2-covered against the real routes; tick together with 12.1 once 12.16, 12.25, 12.32
  and the updater items are in (it says "verify its tests below").

## Next, in order
1. Blocked on other WPs (contract gaps below): 12.16 (snapshot age), 12.25 ("said no" in the askable list),
   12.32 (device-code flag on `Provider`). Each needs only a test once the server side lands:
   - 12.16: `OwnAccount.windows[].known` is always true (`accounts/views.py::_windows`); the app already shows
     "Usage unknown, shared use paused" when `known` is false. Test: write a `quota_snapshots` row aged 1h59m / 2h01m
     and read `/api/app/accounts` through the driver.
   - 12.25: `views.askable` gives no reason after "No thanks"; `asks.create` refuses with 409 "They said no less than a
     day ago" for 24 h. Test with the `clock` fixture at +23h59m / +24h00m.
   - 12.32: add `supports_device_code` (or similar) to `Provider`; the view offers "Use a code instead" on port busy.
2. 12.35, 12.73 (updater): need the signed update manifest and a signing key (WP-release); `createUpdaterArtifacts`
   and the updater `pubkey` are still unset.
3. 12.39 (release workflow, WP-release): call `client/scripts/scan-binary.sh` on every OS build (12.6 is checked on
   the Linux build in `ci.yml`'s unit job).
4. Manual: 12.55, 12.61, 12.64; then 12.1 and 12.3.

## Decisions
- API client generation: `build.rs` generates serde types and one async method per `/api/app/*`, `/api/public/*`,
  `/updates/latest.json` operation. Breaking change check = `tests/codegen.rs`. Enums kept as `String`.
- The view never holds a token: every `/api/app/*` call from the view goes through the `api` command.
- Issuer check: https and same origin under `/auth/`; plain http only for a loopback server. Typed addresses and
  Open in app links refuse http (the switch test passes B's plain origin as the driver's `via`).
- Keycloak redirect: `http://127.0.0.1:<ephemeral>/callback`.
- Sharing line joins with ", " (spec G56). Settings shows the four notification switches.
- "Not enough room left to give" is the server's own 409 message on answer (`keyconnect_conflict`); the view shows
  the error message, so no special mapping is needed (the old `keyconnect_no_room` branch in `errMsg` is dead).
- keyring uses the pure-Rust Secret Service backend.
- Cancelled Keycloak sign-in: loopback keeps answering 404 for 2 minutes; provider logins close at once.
- Run 3: `session.revoked` from the server (revoked device, group move, role change) no longer signs the app out by
  itself: the app asks `/api/app/me`; only "signed out" (401) ends the session, otherwise it reloads (`Out::Resync`)
  and reconnects (12.14 needed this: a group move closes the stream but the session stays).
- Run 3: `resync` is always handled, even when its id equals the app's last id.
- Run 3: app start lives in `session::resume` (shell and driver share it); `app_version()` is the crate version or
  build-time `KC_APP_VERSION` (release stamping, L2 version drivers).
- Run 3: `test_desktop_loopback.py` keeps its stubs on purpose: a free port per test instead of a definition's
  fixed port; the real routes on claude's port 53692 are covered by 12.28.
- Run 3: purges in `test_desktop_events.py` run 30 days ahead because other tests leave rows written under a moved
  test clock; they delete the slot's events, so do not share a slot with WP-sharing's event tests.

## Contract gaps to raise (need other WPs)
- `OwnAccount.windows` has no split (owner / gifts / group): `owner_pct`, `gifts_pct`, `group_pct` (additive).
- `OwnAccount.windows[].known` never false: stale snapshots (> 2 h) should read unknown (WP-accounts, 12.16).
- `AskableAccount` has no reason for "said no less than a day ago" (WP-sharing, 12.25).
- `Provider` has no "supports device code" flag (WP-accounts, 12.32).
- `LoginStart.weekly_budget_usd` is accepted by `/api/app/logins` but not passed to `logins.start` (WP-accounts;
  the app sends it for metered browser logins).
- `AppEventType` payload names used for notifications: `asker`/`owner` as Person objects, `account_label`, `amount`,
  `unit`, `room_ok`, `queue_position`, `window_label` (WP-sharing).

## Mocks to replace
- None required. `test_desktop_loopback.py` stubs stay by design (see Decisions).

## Known failures
None in WP-desktop paths. A slot whose Keycloak volume predates the current realm export gives 401/503 on web
sign-in: `ops/test-stack.sh <N> down -v` and up again.
