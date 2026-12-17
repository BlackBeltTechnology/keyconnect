## Context

Issue #3: on Ubuntu GNOME the 0.4.0 `.deb` panics while saving the refresh token (`keyring` 3 with
`async-secret-service` drives zbus' blocking API from a tokio worker), and the tray panel opens away from the icon
because the AppIndicator tray reports no icon position.

## Decisions

1. **Keychain off the runtime, Linux only.** `Keychain` on Linux wraps the raw `keyring` calls in `OffRuntime`: each
   call on its own short-lived std thread, a panic becomes a `StoreError`, a call that does not answer within
   `KEYCHAIN_TIMEOUT` (60 s, long enough to answer an unlock prompt) becomes a `StoreError` and its thread is left to
   finish, no global lock. macOS and Windows call their native keychain directly as before. Switching Linux to
   `sync-secret-service` was not chosen: it still blocks the calling tokio worker without a timeout.
2. **A failed write is memory-only, not a failure.** `Tokens` already records a failed write as `remembered() ==
   false` and the shell shows `NOT_REMEMBERED`; the change adds tests (L1 with a store refusing writes, L3 for the
   view) rather than new code. A panicked sign-in task ends with `SIGN_IN_BROKE` instead of looking like a cancel.
3. **Leftover revokes.** The start-up / every-minute pass already cleared revokes whose token never reached the
   keychain (`Ok(None)` = done); on 0.4.0 it could not, because its keychain read panicked too. The pass moves from the
   Tauri glue into `session::revoke_pass` (pure, returns the done ids; the shell removes them in one save) so a test
   with three stale entries covers it.
4. **Panel placement decision is pure.** `placement::gnome_spot(from_tray, pointer, monitors, size)` decides: only a
   tray-menu open with a pointer on a monitor uses `gnome_panel_at`; anything else returns `None` and the shell keeps
   the top-right placement. The L3 view harness has no Rust shell, so the pointer cases (icon in the middle, right
   edge, second monitor) are L1 tests of `gnome_spot`; L3 covers the view side of the sign-in outcomes only.
5. **Linux verification without a VM.** The client is built, linted and tested in an Ubuntu 24.04 container with the
   Tauri system packages, so the `cfg(target_os = "linux")` code compiles and its tests run; gnome-keyring runs in it
   on a private D-Bus session (unlocked, and locked with no prompter) for the opt-in `KC_KEYRING_LIVE` test of the real
   `Keychain`. The GNOME tray placement and the browser sign-in stay manual release-checklist rows.

## Risks

- Under Wayland the XWayland pointer position may be stale while GNOME's tray menu has the pointer; the release
  checklist asks for X11 and Wayland screenshots, and the fallback is top right on Wayland sessions.
