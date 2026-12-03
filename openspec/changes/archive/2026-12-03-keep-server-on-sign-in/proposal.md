# Proposal

## Why

Signing out of the desktop app starts the whole setup again. `sign_out` sets `setup_done = false`, so the
view re-enters the four-step wizard (Server, Sign in, Notifications, Background) although the server, theme,
device label and Open at login are still stored. The account belongs to that server, yet the wizard offers to
change it and asks the finished steps again. Signing in as a different person is not possible at all: the
browser session stays signed in after Sign out (spec "Settings without keys or admin"), so Keycloak signs the
same person in again without asking.

A local server (`ops/staging.sh`, `https://kc.localhost:8443`) must also be typed by hand on the Server step,
although the app could find it.

Approved screens: `mockups/local-and-accounts/` (A1, B1, B4, B5).

## What Changes

- **Sign in again (B4):** after Sign out, or when the app asks to sign in again, the app shows one screen
  "Sign in to KeyConnect" for the stored server, with Sign in and a small "Change server" link. The
  Notifications and Background steps are never asked again once setup was finished on this computer.
- **Change server (B5):** reached only through "Change server". The address is filled with the current
  server, Continue stays off until it differs, Back keeps the server, and the screen says the account belongs
  to its server. Changing it follows the existing switching rules (previous sign-in values cleared).
- **Sign in as someone else (B1):** a Settings row under the user's name. It starts the browser sign-in for
  the same server with a fresh login (`prompt=login`), keeps every local setting, and goes straight back to
  Accounts. The current session stays until the new one is stored, then is revoked as today ("A new sign-in
  replaces the stored session"). Settings shows the server under the name, and Sign out is its own row
  ("Signs <first name> out of KeyConnect on this computer").
- **KeyConnect on this computer (A1):** on the first-run Server step the app checks one fixed address,
  `https://kc.localhost:8443`, and offers "KeyConnect on this computer" with "Use it" only when that server
  answers its public config with a certificate the OS trusts and the config passes the existing checks. "Use
  it" fills the address field; nothing connects before Continue. Same on macOS, Windows and Linux.
- **Not local-trusting:** an L2 guard that requests carrying `Host: localhost` or a loopback
  `X-Forwarded-For` get no access without a key (the 9router CVE-2026-55641 / CVE-2026-56675 class).
- **Not in scope:** several signed-in accounts or servers at once, a server picker, changing how tokens are
  stored, the update check timing. The local certificate setup already exists (`ops/staging.sh ca`,
  `docs/deploy.md` section 9) and is only referenced.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `desktop-client`: setup wizard only on first setup; sign-in screen for the stored server after Sign out;
  Change server on purpose; Sign in as someone else; Settings layout of server and Sign out; local server
  suggestion on the Server step.
- `web-security`: requests are never trusted for coming from localhost (Host or forwarded headers).

## Impact

- Desktop app: `client/src-tauri/src/shell.rs` (`sign_out`, `sign_in` with a fresh-login option, a local
  server probe command, status fields), `settings.rs` (a flag that onboarding was finished), `oidc.rs`
  (`prompt=login`), `client/ui/js/app.js` (sign-in screen, Change server, Settings rows, A1 card).
- Tests: Rust unit (settings flag, probe decision, authorize URL), desktop view e2e (`view.spec.ts`), the
  generated desktop model (`model.spec.ts`: new factors for the screens), L2 driver test for the probe against
  a TLS server, L2 guard test on the stack.
- Docs: `client/AGENTS.md`, `docs/deploy.md` (local staging: the app finds it), the user-facing desktop help if
  any mentions Sign out starting setup.
- No server API change. No migration.

## Discipline Skills

`security-hardening` (the local probe, fresh login, loopback trust guard), `doubt-driven-review` (dropping the
wizard after Sign out changes a shipped requirement).
