# WP-desktop build log

## Done (ticked)
12.2, 12.4, 12.5, 12.7, 12.8, 12.12, 12.15, 12.17, 12.18, 12.19, 12.20, 12.22, 12.23, 12.26, 12.27, 12.29, 12.33,
12.34, 12.36, 12.37, 12.40, 12.41, 12.44, 12.47, 12.51, 12.57, 12.58, 12.60, 12.63, 12.69, 10.31, 10.68.
Run 2: 10.30, 12.9, 12.30, 12.49, 12.56, 12.62, 12.66, 12.67, 12.75.
Run 3: 12.6, 12.10, 12.11, 12.13, 12.14, 12.21, 12.24, 12.28, 12.31, 12.38, 12.42, 12.43, 12.45, 12.46, 12.48, 12.50,
12.52, 12.53, 12.54, 12.59, 12.65, 12.68, 12.70, 12.71, 12.72, 12.74.
Run 4: 6.11, 6.58 (handed over by WP-accounts), 10.57 (for WP-websec), 12.16, 12.25, 12.32, 12.39. 12.58 copy
updated (spec "Live sentence under the limit"; unblocks WP-sharing 8.32: remove its `test.fail()` and tick).

Tests: 39 cargo L1 tests (`flows.rs` 10, `provider_login.rs` 1 (port 1455), `api_client.rs` 7) plus the ignored `codegen.rs`; 15 Playwright view checks (`client/e2e`,
17 runs over 3 themes); 51 L2 tests: `test_desktop_signin.py` 12, `test_desktop_loopback.py` 4,
`test_desktop_accounts.py` 18, `test_desktop_sharing.py` 7, `test_desktop_events.py` 7 (one runs 12 minutes:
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
- 12.3 flows are built and now L2-covered against the real routes; 12.16, 12.25, 12.32 are in (run 4); tick together
  with 12.1 once the updater items 12.35/12.73 are in (it says "verify its tests below").

## Next, in order
1. 12.35, 12.73 (updater L2): the release workflow now builds with `createUpdaterArtifacts` and the updater `pubkey`
   (WP-release `release.yml`), and WP-release serves the manifest (`/updates/latest.json`). Remaining: an L2 harness
   that installs real bundles (macOS .app, .msi, AppImage, .deb, .rpm at 0.9.0) and a truncated AppImage; the
   updater plugin needs a running Tauri app, so the `l2_driver` cannot call it. Likely CI-runner only; ask the parent
   whether these move to the per-OS manual checklist (`client/RELEASE-CHECKLIST.md`).
2. Manual: 12.55, 12.61, 12.64 (rows in `client/RELEASE-CHECKLIST.md`); then 12.1 and 12.3 (12.3's L2 coverage is
   now complete apart from the updater items).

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
- Run 4: busy loopback port: `login::port_busy_state(busy, device_code_fallback)` gives `{message, port_busy,
  device_code}`; the view passes the provider's `device_code_fallback` (`/api/app/providers`) as `connect_login`'s
  `deviceCode`, shows "Use a code instead" only when offered, which restarts with `use_device_code: true`
  (WP-accounts f190a9f). Claude (port 53692, no fallback) stands in for "provider B" in 12.32.
- Run 4: `say(limit, spare)`: "Others can use your tokens until N% are used. You are never stopped." plus " Near the
  reset, others may also use what you likely won't." while "Give away what I won't use" is on (live on both inputs).
- Run 4: askable reason "They said no less than a day ago" (`sharing.asks.SAID_NO`, `said_no_recently`), written by
  WP-desktop in WP-sharing's files with the parent's approval (186a42d).
- Run 4: `keyconnect-desktop --smoke` shows the view and exits 0 at the view's first `status` call;
  `client/scripts/startup-smoke.sh` wraps it (timeout, xvfb on Linux). WP-release's `release.yml` runs it per OS,
  writes the build/sign/scan/smoke summary and gates publish on the `desktop-checklist` environment (cfd9c3a).
- Run 3: purges in `test_desktop_events.py` run 30 days ahead because other tests leave rows written under a moved
  test clock; they delete the slot's events, so do not share a slot with WP-sharing's event tests.

## Contract gaps to raise (need other WPs)
- `OwnAccount.windows` has no split (owner / gifts / group): `owner_pct`, `gifts_pct`, `group_pct` (additive).
- `LoginStart.weekly_budget_usd` is accepted by `/api/app/logins` but not passed to `logins.start` (WP-accounts;
  the app sends it for metered browser logins). Check whether f190a9f changed this.
- `AppEventType` payload names used for notifications: `asker`/`owner` as Person objects, `account_label`, `amount`,
  `unit`, `room_ok`, `queue_position`, `window_label` (WP-sharing).
- Resolved in run 4: stale snapshot `known: false` (7f67d0f), askable "said no" reason (186a42d), device-code flag
  (f190a9f).

## Mocks to replace
- None required. `test_desktop_loopback.py` stubs stay by design (see Decisions).

## Known failures
None in WP-desktop paths. The slot 3 test database has `chatgpt` pointed at the fake OAuth server (12.32 test). A slot whose Keycloak volume predates the current realm export gives 401/503 on web
sign-in: `ops/test-stack.sh <N> down -v` and up again.
