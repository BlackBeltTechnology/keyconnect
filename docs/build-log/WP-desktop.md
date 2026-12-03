# WP-desktop build log

## Done (ticked)
12.2, 12.4, 12.5, 12.7, 12.8, 12.12, 12.15, 12.17, 12.18, 12.19, 12.20, 12.22, 12.23, 12.26, 12.27, 12.29, 12.33,
12.34, 12.36, 12.37, 12.40, 12.41, 12.44, 12.47, 12.51, 12.57, 12.58, 12.60, 12.63, 12.69, 10.31, 10.68.
Run 2: 10.30, 12.9, 12.30, 12.49, 12.56, 12.62, 12.66, 12.67, 12.75.
Run 3: 12.6, 12.10, 12.11, 12.13, 12.14, 12.21, 12.24, 12.28, 12.31, 12.38, 12.42, 12.43, 12.45, 12.46, 12.48, 12.50,
12.52, 12.53, 12.54, 12.59, 12.65, 12.68, 12.70, 12.71, 12.72, 12.74.
Run 4: 6.11, 6.58 (handed over by WP-accounts), 10.57 (for WP-websec), 12.16, 12.25, 12.32, 12.39. 12.58 copy
updated (spec "Live sentence under the limit"; unblocks WP-sharing 8.32: remove its `test.fail()` and tick).
Run 5: 12.1 (every part works: release `.app` builds, launches, startup smoke OK; 12.55 stays manual).
Run 6: 12.3 (parent: implementation task, updater proven on 4 of 5 formats), 12.73.

Tests: 39 cargo L1 tests (`flows.rs` 10, `provider_login.rs` 1 (port 1455), `api_client.rs` 7) plus the ignored `codegen.rs`; 15 Playwright view checks (`client/e2e`,
17 runs over 3 themes); 58 L2 tests: `test_desktop_signin.py` 12, `test_desktop_loopback.py` 4,
`test_desktop_accounts.py` 18, `test_desktop_sharing.py` 7, `test_desktop_events.py` 7 (one runs 12 minutes:
real 30/60/90 s timing), `test_desktop_switch.py` 2, `test_desktop_update.py` 7 (6 pass on macOS + Docker, the .msi case skips off
Windows). All green on slot 6 (update module: slot 3) (stack with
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
- 12.35: awaiting Windows CI run. Every other format passed for real on slot 3 (run 6): macOS .app and AppImage
  install 0.9.1; .deb and .rpm show the notice and fetch no update file. Command for a Windows runner with a stack:
  `bash client/scripts/update-bundles.sh %TEMP%/kc-desktop-update/win msi` then
  `KC_UPDATE_BUNDLES=%TEMP%/kc-desktop-update KC_STACK_UP=1 uv run pytest tests/integration/test_desktop_update.py -k windows`.
  No CI job runs it yet (WP-release's `release.yml` would need one).
- Updater pieces: `shell.rs` `--update-check <server>` (the tray's update code once, one JSON line: `version`,
  `bundle`, `result` none|notice|installed|failed, `detail`, `me`); `build.rs` stamps `KC_APP_VERSION` from the
  `version` in `TAURI_CONFIG`; `client/scripts/update-bundles.sh` (macOS: `<out>/mac app`),
  `linux-update-bundles.sh` (AppImage/.deb/.rpm aarch64, ~20 min in `kc-tauri-spike-linux`; AppImage bundling under
  `APPIMAGE_EXTRACT_AND_RUN=1` works); `tests/integration/test_desktop_update.py` + `desktop_update_linux.sh`.
  Bundles from run 6 are under `/tmp/kc-desktop-update/{mac,linux}` (throwaway keys; rebuild if /tmp was cleared).

## Next, in order
1. Windows .msi run for 12.35 (above), then tick 12.35.
2. When WP-release's per-slot image tags (`KC_IMAGE_TAG`) land: drop the `docker commit` image pinning in
   `test_desktop_update.py`'s `offered` fixture and recreate with the slot's own tag.
3. Manual (human): 12.55, 12.61, 12.64, see checklist below.

## Manual checks for the human (12.55, 12.61, 12.64)
Rows also in `client/RELEASE-CHECKLIST.md`. Local macOS app to try: `cd client && npm run tauri -- build`
(from a shell without Finder Automation permission: `CI=true npm run tauri -- build`), then open
`client/src-tauri/target/release/bundle/macos/KeyConnect.app` (ad-hoc signed, 0.0.0). Server: a running stack, e.g.
`http://localhost:8480`.
- [ ] 12.55 Background tray app (macOS, Windows, Linux): Settings > Open at login on; reboot; have a group member
  create 2 asks; click the tray icon. Pass: tray icon only (no dock/taskbar window), indicator shows 2, popover
  opens on click (Linux: tray menu > Open KeyConnect).
- [ ] 12.61 System notifications (each OS): on an ask notification click "Yes, give 10%". Pass: buttons where the OS
  supports them and the answer arrives; otherwise clicking the notification opens the popover on Asks.
- [ ] 12.64 Screens not drawn in the mockup (one OS): port busy, .deb/.rpm update notice, version mismatch, weekly
  budget and fee fields, "Usage unknown, shared use paused", ask-limit messages, "Paused by an admin", device label
  field. Compare with `openspec/changes/archive/2026-11-20-build-keyconnect-gateway/mockups/app`. Pass: existing components and tokens only.
- [ ] 12.79 Popover look per platform: Windows 11 / 10 and Ubuntu GNOME (X11 and Wayland) rows of
  `client/RELEASE-CHECKLIST.md` row 4. macOS checked by the user on the 12.76 build (opens from the key icon).

## Decisions
- Run 6: the update module recreates keyconnect-api from a `docker commit` of the slot's running container
  (`keyconnect/api:update-test-<port>`): `keyconnect/api:dev` is shared by all slots, and with the containerd store
  the running image vanishes once another builder retags it, so `--no-build` picked up a foreign (broken) build.
- Run 6: deb probe finds the binary with `dpkg -L <Package>` (`dpkg-deb -c` lists `usr/bin/...` without `./`).
- Run 5: local `npm run tauri -- build` keeps `targets: all` (CI needs the .dmg). The dmg step's Finder AppleScript
  times out (-1712) from an agent shell; `CI=true` makes the bundler skip it. Not changed in config.
- Run 5: `--update-check` lives in the release binary (like `--smoke`); `KC_ACCESS_TOKEN` is only read there.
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
- Popover look (12.76, user decision: ready-made components, no own geometry). macOS uses
  `tauri-plugin-nspopover` (freethinkel/tauri-nspopover-plugin, git only, pinned to rev
  `b571e0e665da7016d967bbf027b92951ac88f78e`, 4.1.0, MIT). Source review (src/lib.rs 190 lines, src/popover.rs 54):
  `to_popover` moves the window's content view into an `NSViewController` of a new transient `NSPopover` sized to the
  window frame and leaves an empty placeholder in the window; `show_popover` anchors it to the status-item button
  (`NSRectEdge::MaxY`). No network, file, process or unsafe-pointer use beyond AppKit calls; `src/action.rs` is not
  compiled (not in the module list, needs the absent `icrate`). Caveats handled in `shell.rs`: it looks the tray up
  by the hard-coded id `"main"` (our `TRAY_ID` is now `"main"`) and unwraps it, so `to_popover` runs only when the
  tray was built; its show/hide call AppKit on the caller's thread, so the shell wraps them in
  `run_on_main_thread`; after `to_popover` the window itself must never be shown (it would be an empty window), so
  every show goes through the popover. BrowserFlow switches the popover to `ApplicationDefined` for the flow and back
  to `Transient`. It adds the old `cocoa` / `objc` crates (future-incompat warning from the `block` crate).
  Known: a show right at app start (first-run wizard) can open before macOS has placed the status item (its rect
  reads the screen origin), so the popover appears away from the icon; clicking the icon opens it in place.
  Windows / Linux: `tauri-plugin-positioner` (`TrayCenter`, `BottomRight` before the first tray click, GNOME
  `TopRight`) plus `placement::fit_in` into the monitor work area (the positioner uses the full monitor).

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

## Requests to other WPs
- WP-sharing: 8.32 is unblocked since run 4 (`say()` copy); remove `test.fail()` and tick.
- WP-release: the build-time version fix above is in `client/` (no `release.yml` change needed). An optional
  Windows job could run `test_desktop_update.py -k windows` (see Next 4).

## Known failures
None in WP-desktop paths. The slot 3 test database has `chatgpt` pointed at the fake OAuth server (12.32 test). A slot whose Keycloak volume predates the current realm export gives 401/503 on web
sign-in: `ops/test-stack.sh <N> down -v` and up again.
