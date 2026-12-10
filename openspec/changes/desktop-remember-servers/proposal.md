# Proposal

## Why

The desktop app holds one sign-in. Going to another server, or to another person on the same server, revokes the
current sign-in and needs a full browser sign-in to come back. Settings also mixes three overlapping controls
("Sign in as someone else", "Change server", Sign out in its own section), and the sign-in screen puts the server
first, so people with one server meet a server choice they don't need and don't know how to fill in.

Approved screens: `mockups/remember-servers/` (A1, A1b, A2, A2b, A3, A3b, A4, A5).

## What Changes

- **Accounts, not servers:** the app remembers each account it signed in to: one person on one server. Two
  people on the same server are two accounts. One account is active at a time.
- **One account list in Settings (A1, A1b):** rows show the person with the server as small text under the
  name, the active one checked. Tapping a row switches to that account. An account whose sign-in ended shows
  "Sign in". Under the list: **Add account** and **Sign out**. "Sign in as someone else", "Change server" and
  the separate Sign out section go. With one account the card shows that user, small server text, Add account
  and Sign out.
- **Switch without signing out:** switching resumes the chosen account's stored session without a browser
  sign-in; the previous account stays signed in. **BREAKING (behavior):** switching no longer revokes the
  previous sign-in.
- **Add account (A2, A2b):** defaults to the active server, shown as small text, with Sign in (the browser asks
  which person). "Other server" reveals the server field only when needed.
- **Sign out removes the account:** it revokes the active account's sign-in and removes it from the list; the
  revoke is kept pending in the keychain until it succeeds, also across restarts. An account whose sign-in ended
  and cannot sign in again (server gone, person left) is removed with "Remove account" in its "Finish in your
  browser" sheet. There is no separate Forget.
- **Signed-out screen (A3, A3b):** with remembered accounts it lists them plus Add account; with none it shows
  "Sign in to KeyConnect", the server as small text, Sign in and "Other server".
- **"Open in app" link (A4):** "Switch to <host>?" shows the account there, with No / Switch; no setup step list.
- **Only the active account is live:** events and notifications come from the active account; each account keeps
  its own event cursor.
- **Migration:** the existing single sign-in becomes the first account at the first start, offline too, with no
  sign-in; an interrupted conversion finishes at the next start.
- **Gate:** before building, an L2 check confirms that adding a second person on the same server (fresh Keycloak
  sign-in in the same browser) does not end the first person's offline session.
- **Not in scope:** several accounts live at once, a tray menu switcher, merged notifications, server changes.
  The first-run setup wizard is unchanged.

## Capabilities

### New Capabilities

_None._

### Modified Capabilities

- `desktop-client`: sign-ins are kept per account (server + person) and switched without revoking; Settings shows
  one account list with Add account and Sign out; "Sign in as someone else", "Change server" and the
  switch-clears rule are removed; the signed-out screen and the switch prompt show accounts with the server as
  secondary text; only the active account delivers events.

## Impact

- `client/src-tauri/src/settings.rs` (accounts map keyed by server + subject, active account, migration),
  `tokens.rs` (keychain entry per account), `session.rs` (switch, add, sign-out-removes, pending revokes per
  account), `shell.rs` (deep link switch, event stream per active account).
- `client/ui/js/app.js`: Settings account card, Add account, signed-out screen, switch prompt.
- Tests: L1 Rust, view L3 (`client/e2e/view.spec.ts`, desktop model), L2 desktop integration on the test stack.
- No server, API or Keycloak change. Dormant sign-ins stay subject to Keycloak's offline session idle timeout
  and remain visible and revocable as devices on the website.

## Discipline Skills

`security-hardening` (several long-lived offline sessions in the keychain, token-to-account binding),
`doubt-driven-review` (settings and keychain migration on update cannot be undone for installed apps).
