# Proposal

## Why

A desktop app set up through the website's "Open in app" link asks the user to sign in again on every start.
The link path saves only the server address; the server's Keycloak issuer and desktop client id are saved only
when the address is typed (`check_server`). At start `resume()` needs both, silently gives up, and the view
shows the sign-in step although a session sits in the keychain (observed on the maintainer's Mac:
`settings.json` holds `server` with `issuer: null`, `client_id: null`, `used_servers: []`). The view also
never leaves the setup screen once it entered it, and the spec never states that a signed-in app resumes, so
no test caught either.

## What Changes

- A successful sign-in remembers the server's issuer, desktop client id and the server as used, whichever way
  the server was chosen. Writes go to the current settings under the lock, only if the server is unchanged.
- At start a stored session with remembered values resumes without a sign-in step, also offline; a half
  finished wizard continues after Sign in.
- Old installs repair themselves at start from the public config the app already reads there (no extra
  request); version outcomes (`must_update`, API mismatch) are kept.
- A remembered issuer is re-checked at start (same origin, https, `/auth/`) before a token is sent to it.
- Changing the server through a link clears the previous issuer and client id.
- Signing in again revokes the previously stored session (best effort, retried).
- The view leaves the setup screen when the app reports it is signed in and setup is done.
- The app asks to sign in again only for the listed reasons; a keychain read error shows a notice.
- **Not in scope:** several servers or a server picker in Settings (deferred by the product owner).

## Discipline Skills

`security-hardening` (where a refresh token may be sent; stored issuer re-check), `doubt-driven-review`
(token lifecycle, revoke on re-sign-in), `systematic-debugging` (bug reproduced on the maintainer's Mac first).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `desktop-client`: new requirements "Signed-in app resumes at start", "When the app asks to sign in again",
  "Remembered sign-in values are checked at start", "Changing the server clears its sign-in values", "A new
  sign-in replaces the stored session"; "Open in app link needs confirmation" remembers servers signed in to.

## Impact

- `client/src-tauri/src/session.rs`: `resume` takes optional remembered values, checks them, falls back to the
  config it reads, returns the outcome (resumed with config to remember, needs sign-in, version mismatch).
- `client/src-tauri/src/config.rs`: issuer check usable on a stored issuer string.
- `client/src-tauri/src/settings.rs`: `remember`, `forget_server_config`.
- `client/src-tauri/src/tokens.rs`: report a keychain read error instead of treating it as "no session".
- `client/src-tauri/src/shell.rs`: `sign_in` remembers under a fresh lock and revokes the previous session;
  `resume` persists the outcome; link paths clear issuer and client id; status says whether a session exists.
- `client/ui/js/app.js`: leave setup when the status says signed in and setup done; continue the wizard after
  Sign in when signed in.
- Tests: `client/src-tauri/tests/session.rs` (wiremock + memory store), `tests/rules.rs` (pure settings
  helpers), `tests/flows.rs` (settings file round trip), `client/e2e/view.spec.ts` (status setup true → false,
  wizard continue), manual check on this Mac.
- No server, API or database change.
