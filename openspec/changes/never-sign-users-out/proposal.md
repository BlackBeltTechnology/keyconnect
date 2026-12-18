## Why

The user's rule: "Never disconnect the user! Users should never have to sign in again!" It applies to the desktop
app's sign-in to KeyConnect and to the provider accounts KeyConnect holds, as far as KeyConnect controls them.

An investigation of every path that drops the desktop session or disconnects a provider account found that the app
treats several transient failures as "session gone", and in one case revokes a live session itself. The server's
reconcile turns a missing LiteLLM deployment into "removed", and keep-alive stops for a suspended owner after 30
days. Each of these makes a person sign in again or reconnect without anyone asking for it.

## Findings

### a) Desktop app: where it drops its stored session or shows sign-in

| Path | Evidence | Signs out today? | Should it? | Fixed how |
|---|---|---|---|---|
| Keycloak refresh answers `invalid_grant` | `client/src-tauri/src/oidc.rs:104`, `tokens.rs:253-256` | yes, token deleted | yes (session gone) | kept |
| Keycloak answers any other 400/401 (`invalid_client`, `invalid_request`, `unauthorized_client`, a proxy's 401 page) | `oidc.rs:104` maps every 400/401 to `Refused` | yes, token deleted | no | only `invalid_grant` is `Refused`; the rest is transient |
| Keycloak unreachable, 5xx, timeout | `oidc.rs:105`, `tokens.rs:258` | no (Network) | no | kept, plus background retry |
| Server answers 401 to an API call | `api/mod.rs:157` -> `ApiError::SignedOut` | the screen goes to sign-in | no | 401 renews the token once; only `invalid_grant` signs out |
| Server answers 401 on the event stream, a poll or `/me` after `session.revoked` | `events.rs:264`, `events.rs:303`, `events.rs:316`, `events.rs:384` -> `Out::SignedOut` | yes | only when Keycloak says the session is gone | same rule as API calls |
| `Out::SignedOut` handling | `shell.rs:913`, `shell.rs:963-965` "A 401 may come from the server while the Keycloak session lives on: revoke it rather than drop it" | yes, and **revokes the live offline session** | no | `SignedOut` now only follows `invalid_grant`, so nothing live is revoked |
| Laptop sleep: access token expiry kept on the monotonic clock (`tokio::time::Instant`), which stops during sleep on macOS and Linux | `tokens.rs:236` | after a sleep longer than the 5-minute token life the app sends an expired token, the server answers 401, the app revokes its session (rows above) | no | expiry also checked against wall-clock time; a 401 renews anyway |
| Server and Keycloak clocks apart, or a new Keycloak signing key inside the 30 s JWKS refetch throttle | `server/api/src/keyconnect_api/auth.py:126`, `security/oidc.py:204`, `security/oidc.py:222` -> 401 | yes (rows above) | no | client renews once, then treats a repeated 401 as transient ("Reconnecting…") |
| Server restart, network error, 5xx | `events.rs:250-268`, `api/mod.rs:165` | no | no | unchanged |
| Keycloak restart or upgrade (offline sessions are stored in Postgres) | refresh gets a network error or 5xx meanwhile | no | no | L2 check added |
| Keychain read fails at start (locked keychain, Secret Service not up yet at login, macOS prompt after an update) | `session.rs:100-104`, `shell.rs:713-725`, notice `tokens.rs:13` "Sign in again." | shows sign-in and never retries (token kept) | no | retried in the background with backoff; notice no longer says "Sign in again" |
| Server unreachable at start without remembered issuer (installs from before desktop-keep-login) | `session.rs:116-120` | shows sign-in, no retry (token kept) | no | same background retry |
| Keychain write fails after a rotated refresh | `tokens.rs:212-215` (memory only) | next start reads the older token, Keycloak answers `invalid_grant` (rotation) | no | each later rotation retries the write; cannot be fully guaranteed (see below) |
| Version mismatch (API major) | `session.rs:108`, `shell.rs:727` | no, token kept | no | unchanged |
| Below `minAppVersion` (426) | `api/mod.rs:152-155` | no, latched, token kept | no | unchanged |
| No token stored (`Ok(None)`) | `settings.rs:290-299`, `shell.rs:716-719` | yes ("Sign in") | yes | unchanged |
| Client clock skew | access expiry uses `expires_in` (relative); Keycloak checks expiry itself | no | no | unchanged |
| Offline session idle timeout reached (30 days default, the app only refreshes while it is used) | realm has no `offlineSessionIdleTimeout` | after 30 days without a refresh | no | daily background refresh + 90-day idle timeout |

### b) Server side: what ends the desktop offline session

| Path | Evidence | Ends it? | Fixed how |
|---|---|---|---|
| Offline idle timeout | `ops/keycloak/realm/keyconnect-realm.json:18-24` sets none; Keycloak default 30 days, no max | yes after 30 days without a refresh | realm sets 90 days explicitly, max lifespan off; the app refreshes daily |
| realm-sync re-import | `docs/deploy/examples/_shared/modules/realm-sync/compose.yaml:28-39` (`no-delete` for clients, components, roles); `kc-desktop` is updated in place | no | L2 check (realm-sync runs in `upgrade`) |
| Key rotation | the realm file has no key components (`keyconnect-realm.json:432`), realm-sync never deletes components, so the generated signing and HMAC keys stay | no (a manual key deletion in the admin console would) | documented |
| Keycloak restart or image upgrade | offline sessions persist in Postgres (Keycloak 26) | no | L2 check |
| keyconnect-owns-membership migration and `realm-cleanup` | `identity/realm_cleanup.py:54-66` deletes two realm roles and the `kc-sync` client only; marks emails verified | no | none needed |
| Suspension by an admin | `security/devices.py:45` `end_user` deletes every offline session | yes (admin action) | stated as intended |
| Device revoke / app Sign out | `security/devices.py:33` | yes (user or admin action) | stated as intended |
| `deploy.sh upgrade` | backs up, then `up` (Keycloak recreated only when its image changes, realm-sync re-runs) | no | L2 check |
| `deploy.sh restore` of the Keycloak database | restores the sessions as of the backup; with "Revoke refresh token" on, every app that refreshed after the backup holds a token the restored database does not know | yes, for practically every app | cannot be guaranteed while rotation is on (see below) |
| Public URL / issuer change | refresh tokens carry the old issuer | yes | operator action, documented |

### c) Provider accounts: automatic disconnects

| Path | Evidence | Today | Fixed how |
|---|---|---|---|
| LiteLLM deployment missing after a successful KeyConnect write (up to 20 % at once) | `litellm_admin/deployments.py:143`, `:243` | account "removed", gifts end, refresh stops (`refresh.py:34`), owner must reconnect | deployment recreated, account paused by an admin ("Paused by an admin"), login kept alive; owner, group admin or realm admin decides |
| More than 20 % missing | `deployments.py:233-240` | recreated, alert | unchanged |
| Owner suspended | `identity/tenancy.py:97` `pause_owned` | paused (good); keep-alive stops after 30 days (`accounts/schedule.py:73`, `runner.py:68`), so the provider login can lapse and need a sign-in after restore | keep-alive continues while suspended |
| Owner leaves the group, group deleted | `membership.py:217`, `membership.py:398` | paused | unchanged |
| User or group deletion | users are never deleted (suspend only), groups are soft-deleted, accounts have no cascade from users | none | unchanged |
| Migrations | no migration deletes accounts or credentials (`db/migrations/versions/*`) | none | pinned by a test |
| Disconnect (`accounts/disconnect.py`) | called only from the owner route (`routes/app/accounts.py:238`) and group admin route (`groupaccounts.py:211`) | user or admin only | pinned by a test |
| Cleanup jobs | `disconnect.retry_due` finishes only disconnects someone asked for | none | unchanged |
| Provider definition withdrawn by a release | `refresh.py:183-185` skips refresh | login can lapse | documented (release decision) |

### d) Provider refresh

- An access token in use refreshes at 80 % of its lifetime (`accounts/schedule.py:7`, `:17`); an idle account keeps
  alive at the smaller of the provider minimum and 80 % of the refresh-token lifetime, jittered up to 10 % earlier
  (`schedule.py:21-29`).
- Failures back off 30 s doubling to 15 min (`schedule.py:52`) and set "refresh failing" (`refresh.py:259-265`),
  which is not routed to and is retried indefinitely. Only `invalid_grant` (`oauth.py:154-163`, `refresh.py:239`) and
  a GitHub 401 on the Copilot exchange (`oauth.py:333`) set "needs login". A long run of failures never turns into
  "needs login". Pinned by a new test.

## What Changes

- Desktop: sign out only on Keycloak's `invalid_grant` for the refresh token. Every other failure keeps the stored
  session, retries with backoff and the footer shows "Reconnecting…". A server 401 renews the access token once
  instead of signing out; nothing ever revokes a session the user did not sign out of.
- Desktop: access-token expiry is checked against wall-clock time too, so a laptop waking from sleep refreshes
  first.
- Desktop: every remembered account's session is refreshed at start and at least once a day while the app runs.
- Desktop: a keychain that cannot be read at start, or a server that cannot be reached without remembered values, is
  retried in the background; the app resumes on its own.
- Realm: `offlineSessionIdleTimeout` 90 days, `offlineSessionMaxLifespanEnabled` false, explicit.
- Server: a missing LiteLLM deployment is recreated and paused by an admin, never "removed". Keep-alive continues
  for a suspended owner.
- L2: a desktop session made before a Keycloak restart and before `deploy.sh upgrade` still works after them.

## What cannot be guaranteed

- **A provider revoking a login** (password change, revoked app, provider policy): KeyConnect gets `invalid_grant`
  and must show "Sign in again".
- **A person or an admin ending a session**: Sign out, a device revoke on the website, an admin suspending the person.
- **Refresh-token rotation (web-security "Refresh tokens rotate")**: when Keycloak rotates a refresh token and its
  answer is lost (network cut, sleep, crash mid-request) or the new token cannot be written to the keychain before
  the app quits, the app holds a token Keycloak no longer accepts and the person must sign in again. The same applies
  to every desktop app after `deploy.sh restore` of a Keycloak backup. Only turning "Revoke refresh token" off
  removes this; that is a security decision for the user (see design, Open Questions).
- **No keychain** (Linux without a secret service): tokens live in memory only, so each start asks to sign in.
- **An operator changing the public URL** (the issuer) or deleting realm keys by hand.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `desktop-client`: "When the app asks to sign in again" (only `invalid_grant`), "Remembered sign-in values are
  checked at start" (background retry); new "Sessions are kept alive in the background" and "A server refusal is not
  a sign-out".
- `web-security`: "Keycloak realm session values are fixed" (offline idle 90 days, no max); new "Offline sessions
  survive upgrades and restarts".
- `subscription-accounts`: "Accounts of a disabled owner" (keep-alive continues); new "No automatic disconnect" and
  "Long refresh failure never asks to sign in".
- `litellm-admin`: "Admin delete detection" (missing deployment recreated and paused, never removed).

## Impact

- Desktop: `client/src-tauri/src/{oidc,tokens,api/mod,events,shell}.rs`, new `keepalive.rs`; tests in
  `client/src-tauri/tests`; the keychain notice text in `client/e2e/view.spec.ts`.
- Realm: `ops/keycloak/realm/keyconnect-realm.json` and its realm-sync copy.
- Server: `litellm_admin/deployments.py`, `accounts/schedule.py`, `accounts/runner.py`; unit tests.
- L2: `tests/integration/test_desktop_never_signs_out.py`, realm value checks.
- Docs: `docs/members/desktop-app.md`, `docs/deploy.md`.

## Discipline Skills

`security-hardening` (token handling, session lifetime), `doubt-driven-review` (realm lifetime change, reconcile
behaviour), `systematic-debugging`
