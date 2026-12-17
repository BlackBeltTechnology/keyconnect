## Why

Two bugs a colleague hit with the KeyConnect desktop app 0.4.0 (`.deb`) on Ubuntu GNOME make it unusable there:

1. **Sign-in never finishes** (GitHub issue #3). The browser sign-in and the code exchange work, then the app panics
   while saving the refresh token to the Linux keychain: `keyring` 3 with `async-secret-service` drives `zbus` 4
   blocking calls from a tokio worker ("Cannot start a runtime from within a runtime"). The panic kills the sign-in
   task, the app stays on "Finish in your browser", and every retry leaves another entry in `pending_revokes`.
   macOS and Windows use native keychain APIs and are not affected.
2. **The panel opens on the wrong side.** The tray panel opens at a fixed top-right (or centred) spot instead of under
   the KeyConnect icon, because Ubuntu's tray (AppIndicator) never tells the app where the icon is.

Also from #3: the Linux `.desktop` entry declares `x-scheme-handler/keyconnect` but its `Exec` has no `%u`, so
`keyconnect://` links start the app without the link.

## What Changes

- **Keychain calls never run on the async runtime.** On Linux every keychain get, set and delete runs off the tokio
  workers (or through a synchronous Secret Service backend), so it cannot panic there. macOS and Windows are unchanged.
- **A sign-in never hangs silently.** A failed keychain write ends the sign-in with the existing "cannot be
  remembered" behaviour (memory only, notice shown) instead of a stuck screen; a sign-in task that fails for any reason
  ends "Finish in your browser" with an error.
- **Leftover revokes are cleared.** Tokens left in `pending_revokes` by failed attempts are revoked and removed at the
  next start.
- **Panel under the icon on Ubuntu.** When the panel opens from the tray, it is placed under the pointer (which is on
  the icon), on the monitor the pointer is on, just below the top bar and inside the work area. Without a pointer
  position (pure Wayland), the current placement stays.
- **Deep links on Linux.** The `.desktop` entry's `Exec` passes the link (`%u`).

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `desktop-client`: "Token storage" (keychain failures never hang a sign-in), "Popover look per platform" (Ubuntu GNOME
  panel under the tray icon), and a Linux deep-link requirement.

## Impact

- `client/src-tauri`: `tokens.rs` (Keychain), `session.rs` / `shell.rs` (sign-in failure path), `settings.rs`
  (pending revokes), `placement.rs` + `shell.rs` `place()` (pointer-based placement), `tauri.conf.json` or a desktop
  template (`%u`), possibly `Cargo.toml` (`keyring` features).
- Tests: Rust unit tests (keychain wrapper off the runtime, placement maths incl. two monitors), existing desktop UI
  tests; a manual check on Ubuntu 24.04 GNOME (X11 and Wayland) in the release checklist.
- No server change. Fix ships in the next desktop release.

## Discipline Skills

`systematic-debugging`, `security-hardening` (tokens in the keychain, revokes)
