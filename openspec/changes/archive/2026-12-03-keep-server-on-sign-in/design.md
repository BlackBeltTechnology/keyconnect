# Design

## Context

See proposal.md (Why). Current code:

- `shell.rs::sign_out` drops the connection and sets `settings.setup_done = false`; `Status.setup` is
  `conn.is_none() || !setup_done`, and the view (`app.js`, `setup()`) then picks the wizard step from
  `signed_in` / `server` / `pending_link`. So every sign-out lands in the four-step wizard.
- `sign_in` already keeps the current connection until the new one is attached and revokes the replaced
  session (`c.replaced` -> `session::retry_revoke`). The authorize URL (`oidc.rs::authorize_url`) sends no
  `prompt`, so Keycloak reuses the browser session.
- `check_server` normalises a typed address, runs `session::discover` and stores server, issuer and client id;
  `config::check(server, body)` is the pure public-config check (issuer same origin, `https`, `/auth/`).
- The HTTP client is reqwest with `rustls-tls-native-roots`: it trusts the OS store on macOS, Windows and
  Linux, so a CA added with `ops/staging.sh ca` + the OS trust command (docs/deploy.md section 9) is trusted.
- `Settings` is `#[serde(default)]` without `deny_unknown_fields`: a new field loads as its default and older
  builds ignore it.
- Server side: `X-Forwarded-For` is read only when the TCP peer is Caddy and only for rate limits/logs
  (`security/ratelimit.py`); no route grants access for being local. The guard is a regression test.

## Goals / Non-Goals

**Goals:** sign-out and "sign in as someone else" never re-run onboarding or ask for the server; the local
suggestion cannot be spoofed by whatever listens on localhost; one behaviour on every OS.

**Non-Goals:** several stored accounts or servers; token storage changes; a server picker; changing the
first-run wizard beyond prefilling the server on "Run setup again".

## Decisions

1. **`onboarded` flag instead of reusing `setup_done`.** New `Settings.onboarded: bool`, set by
   `finish_setup`, never cleared by `sign_out`, `sign_in` or a server change. Load migration: `setup_done ==
   true` implies `onboarded = true` (existing installs that finished setup). `Status` gains `onboarded`; the
   view shows the sign-in screen when `setup && !signed_in && server && onboarded && !pending_link`, else the
   wizard as today. After a successful `sign_in` with `onboarded`, Rust sets `setup_done = true` so the app
   lands on Accounts. Alternative: stop clearing `setup_done` on sign-out. Rejected: `setup` would then mean
   two things (signed out vs. onboarding), and every place reading it would need a second condition anyway.
2. **Fresh login with `prompt=login`.** `sign_in` takes `fresh: bool`; `authorize_url` appends `prompt=login`
   when set (OIDC Core 3.1.2.1, supported by Keycloak). Only "Sign in as someone else" passes it; Sign in after
   sign-out does not (the user probably wants the same account; a browser session gives a one-click return).
   Alternative `prompt=select_account`: Keycloak does not implement an account chooser for it. Found in L2:
   Keycloak 26.1+ (pinned 26.8) creates only an offline session for a login with `offline_access`, so the
   app's own sign-in leaves no browser session; one exists when the user is signed in elsewhere (the web
   client). That is the case `prompt=login` is for; without a browser session Keycloak asks for a login anyway.
3. **Sign in as someone else reuses `sign_in`.** No new flow: the existing replace-and-revoke path keeps Ben
   connected until Priya's session is stored. The view runs it from Settings in a sheet ("Finish in your
   browser", Cancel -> `sign_in_cancel`), then reloads `/api/app/me` and toasts "Signed in as <name>".
   Per-user server data (notification prefs, accounts, queue) simply follows the new user; local settings stay.
4. **Change server screen in the view, discovery in Rust as today.** B5 is a view screen; Continue calls the
   existing `check_server`, which stores the new server with its issuer and client id only after discovery
   succeeds (a failure leaves the stored server, issuer and client id untouched, so they never mix). B5 is
   reachable only from the sign-in screen, i.e. while signed out, so no session needs revoking. Continue is
   disabled while
   `normalise(field) == stored server` (same normaliser in JS as `address.rs` rules: scheme, lowercase host,
   port kept, path dropped; covered by shared test vectors).
5. **Local probe as a Rust command `local_server`.** Fixed origin `https://kc.localhost:8443`; reqwest client
   with native roots, no cookie store, no auth header, 2 s total timeout, redirects off; the name
   `kc.localhost` is pinned to `127.0.0.1` and `::1` (`ClientBuilder::resolve`) so a DNS or hosts entry cannot
   send the probe elsewhere. Success = HTTP 200 + `config::check` passes for that origin. Returns the origin or
   null; never stores anything. The view calls it once when the Server step opens on a first run (no server,
   no pending link). Alternatives: scanning ports or mDNS. Rejected (9router lesson: no implicit trust, smallest
   surface).
6. **Settings layout.** Server host under name/email in the account card, "Sign in as someone else" row in the
   same card, Sign out as its own card row with the sub line; the old `hint` with the host next to Sign out
   goes. "Run setup again" fills the stored server into the Server step field.
7. **Loopback-trust guard as tests.** L2: `/v1/chat/completions` without key + `Host: localhost` -> 401, no
   fake-provider hit; `/api/app/me` without token + `X-Forwarded-For`/`X-Real-IP: 127.0.0.1` -> 401; admin host
   with `X-Forwarded-Host: localhost` + `X-Forwarded-For: 127.0.0.1` -> same status/location as without. Plus a
   review of every `request.client`, `x-forwarded-*`, `localhost`/`127.0.0.1` use in `server/` recorded in the
   task.

## Risks / Trade-offs

- [`kc.localhost` not resolvable on Windows] -> the probe pins the name to loopback itself; the sign-in and API
  calls after "Use it" use the system resolver like any typed address. Task 3.4 checks a Windows runner; if it
  fails there, the suggestion is still correct (pinned) and docs/deploy.md tells Windows users to add the hosts
  entry.
- [A local process serves a valid-looking config on 8443 with a trusted certificate] -> it can only be offered,
  never used without the user's Continue and sign-in on that server's Keycloak; an attacker able to install a
  trusted CA on the computer already controls it.
- [`prompt=login` forces a password even for the same person] -> only on "Sign in as someone else", where that
  is the point; normal sign-in again does not send it.
- [Users who signed out mid-first-run] -> keep the wizard (not onboarded), as the spec states.
- [Rollback to the previous release] -> the old build ignores `onboarded`; after a sign-out it shows the old wizard again. No
  data loss.

- [Found in L2: the app's Sign out ends an attached browser session] When the browser already had a Keycloak
  session (e.g. the web client), the app's sign-in attaches its offline session to it; revoking the token or
  deleting the offline session (both measured on 26.8) then ends the browser session too, so the website signs
  out as well (back-channel logout). The shipped spec promised the browser stays signed in; the delta now states
  the real behaviour. Keeping the browser session would need the app's sign-in to never attach to it; left to a
  follow-up decision by the product owner.

## Reviews

- `security-hardening` (1.5): the probe sends no token, cookie or auth header (reqwest without a cookie store),
  follows no redirect, connects only to 127.0.0.1/::1 for `kc.localhost` (pinned), gives up after 2 s, rejects
  bodies over 64 KB before parsing (a hostile local service cannot make the app buffer much), treats any TLS
  failure (untrusted, expired, wrong name) as "none" and stores nothing; "Use it" only fills the field, and the
  existing config checks run again on Continue. `prompt=login` only adds a parameter. Server: no route trusts
  being local (reviewed, pinned by `test_local_trust.py`).
- `doubt-driven-review` (4.2): users mid-first-run keep the wizard (not onboarded); installs that finished setup
  are onboarded at load; rollback to the previous release ignores the field. A pending "Open in app" link still shows its
  confirmation (the sign-in screen needs no pending link). The changed Sign out scenario now states what
  Keycloak does (above) instead of a promise it does not keep.

## Migration Plan

Ships in the next desktop release. Settings load sets `onboarded` from `setup_done`; nothing server-side
changes (the guard is tests only). Rollback: install the previous build.
