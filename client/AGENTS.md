# client

Desktop app, Tauri 2 (design D15), owned by WP-desktop. Rust core in `src-tauri/`; the window is the popover and
renders the bundled view in `ui/` (ported 1:1 from `mockups/app`, strict CSP, no inline style). All networking is
Rust; the view reaches `/api/app/*` only through the `api` command. Rules live in plain modules (L1-testable);
`shell.rs` is the only Tauri glue.
Tests: `cargo test --manifest-path client/src-tauri/Cargo.toml` (L1; `-- --ignored` adds the codegen breaking-change
build), `npm run test:ui --prefix client` (L3 view checks, Playwright, fake `/api/app/*`).

| File | Purpose |
|---|---|
| `scripts/scan-binary.sh` | 12.6: `strings` scan of release binaries for `example.com`, the CI domain and CI group names (CI unit job). |
| `scripts/update-bundles.sh` | 12.35/12.73: `<out> <bundles>` builds 0.9.0 and 0.9.1 with a throwaway updater key, `createUpdaterArtifacts`, plain http allowed (tests only); target dir `<out>/target`. |
| `scripts/linux-update-bundles.sh` | Same for AppImage/.deb inside the spike 2.15 image `kc-tauri-spike-linux` (default out `/tmp/kc-desktop-update/linux`). |
| `scripts/startup-smoke.sh` | 12.39: runs a built binary with `--smoke` (exits 0 once the view called `status`), fails on crash or 90 s timeout; xvfb on Linux. |
| `RELEASE-CHECKLIST.md` | Per-OS manual sign-off (12.55, 12.61, 12.64, 12.79) gating publish via the `desktop-checklist` environment. |
| `package.json` / `package-lock.json` | Tauri CLI (`npm run tauri -- build`: `.app` + `.dmg` on macOS; the `.dmg` styling step drives Finder by AppleScript, so from a shell without Automation permission use `CI=true npm run tauri -- build`), Playwright + axe for `e2e/`. |
| `e2e/playwright.config.ts` | Serves `ui/` statically on 127.0.0.1:4798; projects dark, light, contrast. |
| `e2e/view.spec.ts` | L3 view checks (12.4, 12.15, 12.17, 12.21, 12.24, 12.34, 12.56, 12.40, 12.44, 12.57, 12.58, 12.60, 12.63, 12.69, 12.78, 12.81, 12.82, 12.102, 12.111: Connect sheet search, groups, keyboard, fields, axe; account name title, inline rename, plan fee, short queue, second-account hint; 60 s reload with `page.clock`); `kcBridge.emit` pushes shell events. |
| `src-tauri/Cargo.toml` | Crate `keyconnect-desktop`, lib `keyconnect_desktop`; reqwest trusts the bundled public roots plus the OS store (`rustls-tls-native-roots`: company or local CA); tauri plugins deep-link, notification, updater, autostart, opener, single-instance and positioner (Linux/Windows), nspopover (macOS, git pinned to a reviewed rev); window-vibrancy + windows-sys DWM (Windows); `macos-private-api`. |
| `src-tauri/build.rs` | Tauri build + Rust API client generated from `server/api/openapi.json` (`KC_OPENAPI_JSON` overrides) into `OUT_DIR/api_generated.rs`: reachable schemas as serde structs, one method per `/api/app/*`, `/api/public/*`, `/updates/latest.json` operation. Stamps `KC_APP_VERSION` from the `version` in `TAURI_CONFIG` (`tauri build --config`). |
| `src-tauri/capabilities/default.json` | Main-window permissions (`core:default` only; plugins are driven from Rust). |
| `src-tauri/icons/` | App icons (`tauri icon` set, `icon.ico`, `icon.icns`, `Square*`/`StoreLogo`) and tray icons (`tray-16/24/32.png` brand tile, `tray-template.png`/`@2x` monochrome macOS template), all written by `assets/brand/generate.sh`; keep the names. |
| `src-tauri/tauri.conf.json` | Hidden frameless transparent popover window `main` (`macOSPrivateApi`), `withGlobalTauri`, strict CSP, `keyconnect` deep-link scheme, updater (pubkey set by WP-release, endpoint set at runtime). |
| `src-tauri/src/lib.rs` | Module list, `app_version()` (crate version or build-time `KC_APP_VERSION`), `run()`. |
| `src-tauri/src/main.rs` | Binary entry, calls `run()`. |
| `src-tauri/src/address.rs` | Typed server address rules (`normalise`, `origin`, `host`). |
| `src-tauri/src/api/mod.rs` | `Api` transport: `X-KeyConnect-App`, bearer, no cookies, error envelope, 426 must-update latch, `proxy` for the view; includes the generated client. |
| `src-tauri/src/config.rs` | `/api/public/config` checks: issuer same origin under `/auth/`, API major compat, `minAppVersion`. |
| `src-tauri/src/deeplink.rs` | `keyconnect://open?server=` parsing (server only) and confirm / connect / switch decision. |
| `src-tauri/src/device.rs` | Device label rules (1..64 chars, empty falls back to the OS name). |
| `src-tauri/src/events.rs` | SSE parser, connection state machine (90 s silence, 60 s polling, dedupe by id, footer text), `run` driver; a server-closed stream signs out only when `/api/app/me` says so, else reloads and reconnects. |
| `src-tauri/src/login.rs` | Provider login: authorize URL check (https only), `provider_login` (start, loopback on the provider port, post the redirect while the browser waits, answer it with the outcome or "Finishing in KeyConnect…" after `PAGE_WAIT` 20 s (`provider_login_within` for tests), cancel on port busy), `port_busy_state` (message + "Use a code instead" offer). |
| `src-tauri/src/loopback.rs` | Loopback redirect listener on 127.0.0.1 + ::1 (path + state or 404; port busy message; `late_404()` keeps answering 404 for 2 min after a cancelled Keycloak sign-in); `wait_held` keeps the browser's request open (`Held::answer`) for the real outcome; `page(Page)` fills `src/done.html` (signed in, connected as '<name>' + email, not connected + escaped server message, finishing). |
| `src-tauri/src/done.html` | Template (`{{TITLE}}`, `{{KIND}}`, `{{ICON}}`, `{{HEADING}}`, `{{BODY}}`) of the page the browser shows after a sign-in or connect redirect (KeyConnect layout, system light/dark, CSP, no script; filled by `loopback::page`). |
| `src-tauri/src/placement.rs` | Own placement rules beside the plugins: `fit_in` (positioner result into the work area: off the Windows taskbar, under the GNOME top bar), `linux_look` (GNOME panel; `GDK_BACKEND=x11` under Wayland when XWayland is there, else centred). |
| `src-tauri/src/notify.rs` | Event type to notification kind and per-type switches. |
| `src-tauri/src/oidc.rs` | Keycloak PKCE (S256, `offline_access`), code exchange, refresh, revoke; public client. |
| `src-tauri/src/session.rs` | Flows without Tauri types: `discover`, `resume` (app start, must-update latch), `sign_in` (device label to `PUT /api/app/device`), `sign_out` (revoke retried while offline). |
| `src-tauri/src/settings.rs` | Settings file in the app config dir (server, issuer, used servers, label, theme, last event id); never a token. |
| `src-tauri/src/sharing.rs` | Slider and amount rules (limit min/max, snap, round down, give range, ask and dollar options, gift bar). |
| `src-tauri/src/shell.rs` | Tauri glue (`--smoke`: exit 0 after the view's first `status`): tray (key icon) + menu (Linux menu carries every action), popover look per platform (macOS native NSPopover; Windows flyout with Mica; GNOME top-right panel; `kc://placed` tells the view; `hide` for Escape), commands for the view (`connect_login` emits `kc://login-url` with the authorize URL), deep link, notifications with actions, updater (deb/rpm notice), autostart; `--update-check <server>` runs the update code once and prints one JSON line (L2 updater tests; `KC_ACCESS_TOKEN` adds one `/api/app/me` call). `BrowserFlow`: the popover stays open during a browser sign-in/connect (macOS: NSPopover not transient meanwhile) and comes back to the front when it ends. |
| `src-tauri/src/tokens.rs` | Keychain / memory secret stores, `Tokens` with single-flight refresh and memory-only fallback notice. |
| `src-tauri/src/tray.rs` | Tray menu model. |
| `src-tauri/src/updates.rs` | Update decision (numeric, no downgrade) and deb/rpm no-self-update rule. |
| `src-tauri/examples/l2_driver.rs` | L2 driver: the app's `session`/`tokens`/`api`/`events`/`login` flows as JSON-line commands on stdin/stdout for `tests/integration/test_desktop_*.py` (sign-in, restart, calls, event stream, link switch). |
| `src-tauri/tests/` | L1: `smoke.rs` (exemplar), `rules.rs`, `api_client.rs`, `flows.rs`, `session.rs`, `provider_login.rs` (busy port 1455, 6.11/6.58), `tls_probe.rs` (opt-in `KC_TLS_PROBE_URL`: an OS-trusted CA is accepted), `placement.rs` (12.77), `login_outcome.rs` (browser outcome pages: connected + email, same identity, denied/expired, server error, slow server, escaping), `codegen.rs` (ignored, slow). |
| `ui/index.html` | Bundled view entry with the CSP meta. |
| `ui/styles/tokens.css`, `ui/styles/app.css` | 1:1 copies of the mockup styles. |
| `ui/styles/desktop.css` | Port additions: full-window popover, footer states, `u-*` classes replacing the mockup's inline styles; per-platform look (`html[data-look]`: transparent page over the NSPopover material or Mica, Windows flyout radius and slide, GNOME panel padding, radius, shadow and fade). |
| `ui/js/html.js` | 1:1 copy of the mockup's escaping template. |
| `ui/js/bridge.js` | Tauri `invoke`/`listen` in the app; same-origin `fetch` + recorded calls in a browser (tests; `kcReplies[cmd]` answers a command). |
| `ui/js/app.js` | The view: setup wizard, Accounts, Asks, Settings, sheets, footer; data from `/api/app/*`; `kc://placed` sets the look; Escape closes a sheet, else hides the popover (not on plain Linux); reloads its data every 60 s while shown (and at once when shown again after 60 s), not during setup or with a sheet, expanded account, rename or focused field open. |; Connect sheet: "Search providers" (focus on open, name/id, arrows + Enter, Escape clears, focus kept across re-renders), "Sign in with your plan" / "Use an API key", "More providers", field forms from `fields`. Accounts: name as title with "Provider · Plan · email" under it, inline rename (`state.rename`, Enter/Escape), "Plan fee per month" in the card (PATCH `fee_usd`), short queue text; Connect: "Name (optional)", sign-out hint before a second login (`sign_in_site`), no fee field; while a browser login waits "Copy sign-in link" + "Open browser" (`kc://login-url`, `open_page` `login`) with the private-window hint; outcome: "Connected as '<name>' (<email>)" toast, or "Not connected" + server message kept until Back/Close with "Try again" (browser and device code).
| `ui/vendor/` | 1:1 copy: Geist fonts (OFL), Tabler icon sprite (MIT). |
