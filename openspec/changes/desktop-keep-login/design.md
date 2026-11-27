# Design

## Context

See proposal.md (Why). Code facts this design relies on (`client/src-tauri/src/`):

- `settings.rs`: `server`, `issuer`, `client_id`, `used_servers`, `setup_done`, `last_event_id`, `theme`,
  `device_label` (never a token). Written by many commands (`on_event`, `set_theme`, `finish_setup`, ...).
- `shell.rs`: `check_server` writes server + issuer + client id + `used_servers`; `on_link` (`Next::Connect`)
  and `answer_link` write only `server` (leaving any previous issuer in place); `sign_in` discovers live,
  awaits the browser flow, attaches, saves nothing about the server; `resume` returns early without issuer or
  client id. `status.setup = conn.is_none() || !setup_done`.
- `session.rs`: `resume` builds `Tokens` (keychain read via `Tokens::new`, which turns a read error into "no
  session"), then calls `discover(server)` on every start and ignores its errors (`must_update`, `features`).
- `config.rs::check_issuer(server, cfg)` is applied only inside `discover`.
- `oidc.rs` has `revoke`; `tokens.rs` keys the keychain entry by server origin.
- `client/ui/js/app.js`: `applyStatus` only moves *into* setup; the bootstrap `status` call (line ~683) picks
  step 1 (Sign in) whenever setup is true.

## Goals / Non-Goals

**Goals:** resume after any setup path; repair old installs with no extra request; never send a token to an
issuer that fails the sign-in checks; no stale issuer after a server change; no orphaned offline sessions.

**Non-Goals:** several servers; changes to refresh rotation; the Linux memory-only mode.

## Decisions

1. **The repair lives in `session::resume`, not in the shell.** Signature becomes
   `resume(server, remembered: Option<(issuer, client_id)>, store) -> ResumeOutcome` with
   `Resumed { conn, must_update, features, remember: Option<PublicConfig> }`, `NeedsSignIn`, `Mismatch`.
   It reads the keychain token first (no token or a read error decides without any request), calls `discover`
   once (as today) and, when the config is readable, uses its checked pair, returned in `remember` when it
   differs from the remembered one (also covers a server that rotated its client id). With the config
   unreadable it uses the remembered pair only if `check_issuer_str(server, issuer)` passes. Discover failure with no valid remembered pair → `NeedsSignIn` (token kept);
   `ConnectError::Mismatch` → `Mismatch`. *Why:* one config read per start, version outcomes kept, and the
   whole decision is testable with wiremock and `MemoryStore` like `tests/session.rs` today.
   *Alternative:* a second `discover` in `shell::resume` (first draft); rejected: two reads, results of one
   discarded, no test seam (shell commands need a Tauri app).
2. **Remember on sign-in, under a fresh lock, only if the server is unchanged.** After `session::sign_in`
   succeeds, the shell locks, checks `settings.server == server`, applies `Settings::remember` to the current
   settings and saves. *Why:* a link can change the server during the minutes-long browser wait, and other
   commands write `last_event_id`/`theme`; writing a stale clone would clobber them.
3. **Link paths clear the old pair.** When `on_link`/`answer_link` set a different server they call
   `Settings::forget_server_config()` (issuer and client id to `None`) in the same lock.
4. **Revoke the replaced session.** `session::sign_in` reads the stored refresh token before the flow; after a
   successful sign-in with a different token it calls `oidc.revoke(old)` best effort; a failed revoke is queued
   with the existing "Sign out while offline" retry.
5. **Keychain read errors are not "no session".** `resume` reads the token itself (`store.get`), maps a read
   error to `NeedsSignIn { keychain_unreadable }` with a notice ("Sign-in could not be read from the keychain")
   and hands the token to `Tokens::with_refresh`, so the keychain is read once per start.
6. **View.** `applyStatus` leaves setup for Accounts when `!s.setup` and the wizard is not mid-flow; the
   bootstrap call and `applyStatus` pick the Notifications step (2) when the status reports a connected session
   but `setup_done` is false. Status gains `signed_in` (connection present).

7. **A login start never opens the popover.** The autostart plugin already starts the app with `--background`,
   but nothing read it, so a login start with no session opened the wizard. `placement::open_at_start(args,
   first_run, needs_setup)` decides; a signed-out app says so in the tray tooltip (`tray::tooltip`).
8. **App-opened popovers wait for the icon.** On this Mac the start opened the NSPopover before the status item
   was placed, so it appeared at the bottom-left corner with its arrow there. `show_placed` polls `tray.rect()`
   (up to 5 s, `placement::icon_placed`) before showing; on macOS it shows nothing rather than a misplaced
   popover. Used for the start, links and a session ended at the server; tray clicks keep `show`.

## Risks / Trade-offs

- [Keychain prompt after each new build] Unsigned (ad-hoc) builds get a new code signature per build, so macOS
  asks for the login keychain password before the app can read its stored session; the start waits on that
  dialog. Seen on this Mac with a dev build. Clicking Allow once per build fixes it; Developer ID signing removes
  it for releases (not part of this change).

- [Keycloak revoke scope] Keycloak <= 26.0 revoked every offline session of the user for the client on a
  refresh-token revoke, which would end the new session too; from 26.1 it revokes the token's own session. The
  pinned image is 26.8; `tests/integration/test_desktop_keep_login.py` fails if a downgrade brings the old
  behaviour back.

- [Reservations of the old token in flight during revoke] → revoke happens after the new token is stored and
  attached; the old token is no longer used by this app.
- [A server that rotates its client id] → the remembered pair is used until a refresh is refused, then sign-in
  rewrites it (spec "When the app asks to sign in again").
- [Old install, server down at first fixed start] → sign-in step shown once; the token is kept, so the next
  start with the server up resumes without sign-in.

## Migration Plan

No data migration; the settings file gains values on the next sign-in or start. Rolling back to the previous release keeps
working: the old app reads the now-filled issuer and client id and resumes (an old link to another server
reintroduces the old stale-issuer bug only in the old binary).
