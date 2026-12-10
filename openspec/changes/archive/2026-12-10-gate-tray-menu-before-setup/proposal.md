# Proposal

## Why

The desktop app's tray menu works the same way while the app is not set up. On a first run, before the setup
wizard is finished, right-clicking the tray icon and choosing Settings… leaves the wizard for Settings, and the
Settings Back button goes to Accounts. That puts the user in the main app with no server and no sign-in. The
other app items (People asking you, Ask for tokens…, Connect an account…) leave the wizard the same way. The
"Sign in to KeyConnect" screen shown after Sign out has the same hole. A user reported it.

Cause: `on_menu` (shell) emits `kc://go <screen>` with no check, `actions.go` (view) sets `state.screen` with
no check, and the view only goes back to setup on the next `kc://status`.

## What Changes

- While the app needs setup or a sign-in (`status.setup`: no connection, or the wizard not finished), the tray
  menu shows People asking you, Ask for tokens…, Connect an account… and Settings… **disabled** (greyed out).
- Open metrics and API access are enabled **only when a server is stored**, in every state. They are disabled
  on a first run before the Server step stores an address.
- Quit KeyConnect and, on Linux, Open KeyConnect stay enabled. Open KeyConnect shows the popover on the wizard
  or sign-in screen.
- The menu at app start, before the first status, is built gated: app items disabled, and web items disabled
  until the stored server is known.
- The view also refuses a `kc://go` jump to an app screen while `status.setup` is true (it stays on the
  wizard or sign-in screen). `kc://go signin` still works. This covers the time before the menu is rebuilt and
  any future sender of `kc://go`.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `desktop-client`: "Tray menu" gains the rule that app items are disabled until setup and sign-in are done,
  and that the web items need a stored server.

## Impact

- `client/src-tauri/src/tray.rs`: `menu()` takes the setup state and whether a server is stored; `Item` gets
  `enabled`.
- `client/src-tauri/src/shell.rs`: `build_menu` passes `item.enabled`; `rebuild_tray` and the start-up menu
  pass the state.
- `client/ui/js/app.js`: `actions.go` ignores app screens while `status.setup`.
- Tests: `client/src-tauri/tests/rules.rs` (menu model), `client/e2e/view.spec.ts` (view guard).
- No server, API or settings-file change.

## Discipline Skills

None apply (no auth, untrusted input, endpoint, or migration; UI state gating only).
