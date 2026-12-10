# Design

## Context

See proposal.md - Why. Approved screens: `mockups/remember-servers/`. Current desktop state (`client/src-tauri/src`):

- `settings.rs` `Settings` (`#[serde(default)]`, whole file rewritten on every `save`, ~10 call sites in
  `shell.rs`) holds one `server`, `issuer`, `client_id`, `last_event_id`, plus `used_servers` and device-wide
  values. `forget_server_config` clears issuer and client id on a switch.
- `tokens.rs`: keychain service `com.keyconnect.desktop`; `Tokens` holds an immutable entry `key` (today the
  server origin) and `keep()` writes rotated refresh tokens to it; single-flight refresh is a per-instance mutex,
  and a refused refresh deletes the keychain entry. Linux without a secret service: `shell.rs::store()` still
  returns the keychain store, writes fail, and the token lives only in the `Tokens` state (`remembered=false`).
- `shell.rs::check_server` (wizard Server step, typed address) calls `settings.remember()` before any sign-in,
  overwriting `server`, issuer, client id and `used_servers`.
- `session.rs`: `resume(server, remembered, store)` reads `store.get(server)` and builds `Tokens` on that key;
  `sign_in` stores under `server`; `sign_out` calls `/api/app/signout` (ends the device row on the website and the offline session) and then revokes at Keycloak; `retry_revoke` retries the Keycloak revoke in memory only.
- `oidc.rs`: `TokenResponse` has no `id_token`; the client verifies no ID token. `/api/app/me` returns
  `user_id` (the Keycloak subject the server took from the validated access token), `name`, `email`.
- `shell.rs`: one events task; `on_event` writes `settings.last_event_id` with no account identity;
  `remember_server` checks a discovered config against `settings.server`.
- Tests that encode the current one-session behaviour: `tests/integration/test_desktop_switch.py` (A has 0
  offline sessions after a switch), `tests/integration/test_desktop_keep_server.py` (someone-else revokes),
  `client/src-tauri/tests/keep_server.rs`.

## Goals / Non-Goals

**Goals:**
- The account (server + person) is the unit the user sees and switches; the server is secondary text.
- Per-account isolation of tokens, issuer, client id and event cursor.
- A switch to a remembered account costs one token refresh.
- Upgrade converts offline, at the first start, and resumes after a crash.

**Non-Goals:**
- More than one live stream or session in memory at a time.
- Server, Keycloak realm or web client changes. The first-run wizard and "Run setup again" keep their Server step
  (deliberate re-setup); a wizard sign-in follows the account rules.

## Decisions

1. **Local account id; identity learned from the server.**
   ```
   Settings {
     accounts_v: u32,                           // 1 once converted (migration flag)
     active: Option<AccountId>,                 // random local id, e.g. "a-7f3c..."
     accounts: BTreeMap<AccountId, Account>,
     pending_revokes: BTreeMap<RevokeId, PendingRevoke>,   // no secrets
     server, issuer, client_id, last_event_id,  // kept, mirror of the active account (else last used), see 7
     used_servers, device_label, theme, setup_done, onboarded,
   }
   Account { server, user_id: Option<String>, issuer, client_id, name, last_event_id, last_used_at }
   ```
   Keychain key `refresh@<account id>`. The id is local and random, so migration needs no network. `user_id`
   comes from `/api/app/me` after each sign-in (the server derives it from the token it validated, so it is bound
   to that server; another server cannot claim it, because identity only matters within one origin). Same
   `(server, user_id)` -> the new session replaces that account's session; otherwise a new account. A sign-in
   started from a row with `user_id: None` (a migrated account) fills that row; if another row already has that
   `(server, user_id)`, the two merge into the filled row and the other row's session gets a pending revoke.
   `name: None` shows "Your account". Rows and Add account sign in with `prompt=login`. Rejected:
   keying by `sub` from an ID token (the client has no ID-token verification; adding JWKS validation is new
   attack surface for no gain) and keying by email (mutable).

2. **One `Tokens` per account, in a pool.** A `TokenPool` (account id -> `Arc<Tokens>` on `refresh@<id>`) is the
   only way to get tokens: screens, notification actions and pending revokes all share the account's single
   instance, so single-flight refresh holds and no second instance can refresh a rotated token and delete it. A
   switch keeps the old account's entry in the pool (so on Linux without a secret service its in-memory session
   survives for the run). `resume(account, pool)` and `sign_in` take the account id. A new sign-in holds tokens in memory until `/api/app/me` returns `user_id`, then persists under
   the matching or new account id. Right after the code exchange the new token is first recorded as a pending
   revoke (5), so a cancel, quit or crash before `/api/app/me` answers still revokes it at the next start; on
   success it moves to the account and the pending revoke is dropped. If `/api/app/me` fails (network, 401 for a
   missing user row), the pending revoke runs and the error is shown; a 426 shows the must-update message.

3. **Switch = resume first, then activate.** `switch(id)`: resume the chosen account off to the side; on
   `Resumed` stop the current events task, save its cursor, set `active`, start the new events task. On
   `Refused`: forget that token, mark the row "Sign in", start its browser sign-in; current account stays active.
   On `Mismatch`/must-update: stay, show the message. One code path for start and switch.

4. **Events tagged with their account.** The events task captures its account id. `on_event` advances
   `accounts[id].last_event_id` (if the account still exists) and does everything else (footer, notifications,
   view refresh) only when `id == active`. Notifications carry their account id; an action (Yes, give / Open) uses
   that account's `Tokens` against its own server, built on demand, without switching.

5. **Sign out = pending revoke + remove; pending revokes persist.** Each pending revoke gets a random id `r`.
   Order (crash-safe): (0) stop the account's events task and remove its `Tokens` from the pool (under its lock,
   as `forget()` does today); (a) save settings with `pending_revokes[r] = { server, issuer, client_id, since }` (no
   secret); (b) write keychain `revoke@r`; (c) save settings without the account; (d) delete `refresh@<id>`.
   At start: a pending record without `revoke@r` is dropped; an account whose `refresh@<id>` is missing shows
   "Sign in". A retry (now, then every start and every few minutes) checks the issuer exactly like a remembered
   issuer (same origin as `server`, `https`, `/auth/`), refreshes once and writes the rotated token back to `revoke@r`
   before using it, calls `/api/app/signout` (device row and offline session), and falls back to the Keycloak
   revoke; success, or a refused refresh (session already gone), deletes `revoke@r` and the record. After 30 days
   the record and secret are deleted; a refresh resets Keycloak's idle timer, so the session may outlive that and
   stays revocable as a device on the website. Linux without a
   secret service: keychain writes fail, so pending revokes run only while the app runs. Replaces the in-memory-only `retry_revoke`. Remove account only
   applies to rows showing "Sign in", which hold no token, so it deletes the account at once.

6. **Add account = `sign_in(fresh: true)`** on the active server (signed out: the plain `server`), or a typed one
   ("Other server"). Wizard sign-ins ("Run setup again") and "Open in app" sign-ins use the same persist rule (2)
   and never remove accounts. `check_server` and the wizard Server step stop writing settings: discovery results
   stay in memory for that sign-in and are stored on the account (and the server added to `used_servers`) only
   when the sign-in counts. Discovery is checked against the target account's server. Discovery (`remember_server`) is checked against the
   target account's server, not a global `settings.server`.

7. **Keep the legacy fields as a mirror.** `server`, `issuer`, `client_id`, `last_event_id` stay in `Settings` and
   are written as the active account's values (else the last used server's). They drive the signed-out screen
   when no account is left and the tray's web items after Sign out ("Tray menu" "stored server"); before
   conversion every `save` keeps them intact; after a downgrade the older app finds its server, issuer and cursor
   and only asks to sign in.

8. **No `login_hint`.** The app stores no username; the sign-in page asks.

9. **"Account" for both.** A KeyConnect account (a person on a server) and a provider account are both accounts
   in their own scope: Settings manages KeyConnect accounts ("Add account", "Remove account"), the Accounts tab
   manages provider accounts. No other term is introduced.

10. **Implementation notes (from the implementation review).** One shell-wide `ACCOUNTS` lock serialises every
    path that creates, replaces or removes an account's connection (switch, sign-in result, Sign out, Remove
    account, a notification action building a connection), so the pool really is the only `Tokens` per keychain
    entry and `active` matches the live connection. Each connection gets a generation number; its stream's events
    act only while that generation is current, so a replaced connection of the same account cannot sign the new
    one out. A switch refreshes the chosen session (`bearer()`) before it activates; a refused one keeps the
    current account. Retiring a session (`retire`) detaches its `Tokens` (no further rotation), queues the revoke
    with the account's own issuer, then deletes the entry. Before the conversion (`accounts_v == 0`) the mirror
    fields are frozen, so a sign-in while the keychain is locked cannot overwrite the legacy values. A failed
    `rekey` write leaves the new session in memory only (like a missing keychain; notice shown).

## Risks / Trade-offs

- [`prompt=login` for a second person may end the first person's offline session via the shared Keycloak browser
  session (Keycloak 26.1+ attaches offline sessions to the browser session)] -> task 1.1 checks this on the
  test stack before anything else is built (needs a `browser_login` variant that shares one cookie jar across
  sign-ins). If Ben's session ends, the change stops and is re-planned with the user; there is no private-window
  fallback in `tauri_plugin_opener`.
  **Measured (task 1.1, Keycloak 26.8, `tests/integration/test_desktop_remember_accounts.py`):** with and without a
  web-client browser session, a `prompt=login` sign-in as Priya through "Use a different account" in the same
  browser leaves Ben's offline session in place and it still refreshes. The gate passes.
- [More long-lived offline sessions in the keychain] -> each bound to its own server and issuer, listed and
  revocable as a device on the website, revoked by Sign out (Remove account only removes rows that hold no token). The realm sets no explicit
  `offlineSessionIdleTimeout`, so Keycloak's default (30 days) applies; task 5.4 asserts the effective value on the test
  stack so the bound is known, not assumed.
- [Missed asks on inactive accounts] -> by design; events are kept 14 days and arrive after switching back.
- [Downgrade] -> the older app ignores `accounts`, reads `server`, finds no token under its legacy key and shows
  sign-in for that server; when it saves, `accounts` is dropped and the `refresh@` entries are orphaned (valid
  offline sessions, visible and revocable on the website, expiring by idle timeout). Accepted: downgrade is
  blocked by the updater ("No downgrade through the updater") and only reachable by a manual reinstall.
- ["Run setup again" and the first-run wizard still show a Server field] -> deliberate (re-)setup, kept as is; the
  first run is usually reached through "Open in app" or "KeyConnect on this computer", which fill it; normal
  account use never meets it.
- [Unparseable settings file] -> `Settings::load` falls back to defaults today; with accounts that would orphan
  every `refresh@` entry. The unparseable file is moved aside to `settings.json.bad` (never overwritten) and the app
  starts signed out with the notice "Settings could not be read"; the sessions stay revocable on the website.

- [Accepted after the third implementation review cycle] (1) Linux without a secret service: if keychain *reads*
  fail there (not just writes), the one-time conversion never completes; the app behaves as before this change
  (sign in at each start, keychain notice) with the server shown from the legacy fields. (2) A settings write that
  fails while a revoke is queued keeps the revoke in memory and the account's keychain entry in place; a quit
  before it succeeds leaves that entry unreferenced until Keycloak's idle timeout (no enumeration of keychain
  entries exists to find it later). (3) A crash between queuing a Sign out's revoke and saving the settings
  without the account brings the account back at the next start (the pending revoke is recognised as the
  account's own token and dropped): nothing leaks, the user signs out again.

## Migration Plan

Runs at load, before anything else, offline, idempotent:

Conversion runs while `accounts_v == 0` (an older app that rewrote the file drops `accounts_v`, so a re-upgrade
converts again; Sign out never re-creates an account, because `accounts_v` stays 1).

1. `accounts_v == 0` and the legacy key (`server` origin) holds a token: create account id `A`, `accounts[A] = { server, issuer, client_id,
   last_event_id, user_id: None, name: None }`, `active = A`, `accounts_v = 1`; save settings. (Crash here: next start sees the
   account and continues with step 2.)
2. If keychain `refresh@A` is missing and the legacy key (`server` origin) holds a token: write `refresh@A`,
   then delete the legacy key. A failed write keeps the legacy key; the next start repeats step 2.
   At every later start, a legacy key that still holds a token while `accounts_v == 1` becomes a pending revoke
   unless it equals `refresh@<active>` (then it is just deleted), so a failed delete or a later sign-in never
   leaves a live token behind.
3. Resume `A` as usual; `user_id` and `name` are filled from `/api/app/me` when the server is reachable.
4. Legacy file with `server` but no token (signed out, or Linux without a secret service): no account is created,
   `accounts_v = 1`; the plain `server` stays and the signed-out screen shows it as small text.
5. Keychain unreadable: nothing is converted; the app behaves as today ("Keychain cannot be read") and step 1
   runs at the next start.
