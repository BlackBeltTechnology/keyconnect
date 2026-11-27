# Ask in the app, show the group's spare tokens, warn when running low

## Why

On staging the admin opened the Asks tab and found no way to ask anyone: asking lives only at the bottom of the
Accounts tab, as a list that renders as an empty heading when nobody else shares an account. Bob, with no account and
no gifts, can already use Ben's Claude1 through the group's spare tokens, but the Accounts tab returns "No accounts
yet" before the queue is drawn, and the queue never says what the spare tokens contain. Nobody is told when their
tokens run low, which is exactly when asking matters. The desktop text also explains too much.

Mockups (dark and light, with every text cut listed): `mockups/ask-in-app/index.html` (accepted version),
`mockups/ask-in-app/v1.html` (first version).

## What Changes

- **Asks tab**: "Ask someone in <group>" moves here from Accounts, at the top: each askable account with an Ask
  button and a "+ Ask" header button. Empty sections are hidden; with nothing to ask for it says "Nobody in <group>
  is sharing yet." (mockup A, 0).
- **Ask picker**: "+ Ask" opens "Ask for tokens", the same component as "Connect an account": "Search accounts"
  (account name, owner or provider) and a grid "Shared with you" of account + owner, unavailable ones greyed with the
  reason. Picking one (or a row's Ask) shows "Ask <first name>" with Every <window>, How long, Message (optional),
  Back and Send (mockup +1, +2).
- **Group's spare tokens**: the queue item opens to list the accounts in it (account, owner, room for the group) and
  is shown to people with no accounts and no gifts, with "Ask for tokens" and "Connect" (mockup G1, G2). The pool stays
  last and not movable (no change to routing).
- **Running low**: when the best item before the spare tokens has 15% or less left, Accounts shows one line "<N>% left
  this <window>" with Ask and dismiss (until the next window), and the app sends one notification per window ("<N>% left
  this <window>" / "Ask someone in <group>?") and one when nothing before the spare tokens is left ("Out of tokens" /
  "Using the group's spare tokens."), behind a new notification switch "Running low" (mockup 1, 2, 4).
- **Big teams**: lists show the 3 with the most room plus "See all <N>" / "<N> more"; the picker sorts by room and scrolls (mockup M1-M3).
- **More than one team**: one team per person stays; the app explains "You're in more than one team" instead of failing with 403s (mockup M4).
- **Less text**: the cuts listed in mockup row T and per screen (queue line, ask and answer hints, sharing line,
  sign-in text).
- **Server**: `GET /api/app/queue` also returns the spare tokens' accounts with the room each leaves for the caller's
  group; notification prefs gain `running_low` (default on).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `desktop-client`: Asks tab asking, ask picker, spare tokens contents, no accounts yet, running low, notifications,
  shorter text.
- `share-requests`: the queue response lists the spare tokens' accounts.

## Impact

- `client/ui/js/app.js` (view), `client/e2e/view.spec.ts`; `client/src-tauri/src/notify.rs` + `shell.rs` (running
  low notification); `server/api` queue route + notification prefs; `openapi.json` and the generated desktop client.
- No routing, quota or gift rule changes.

## Discipline Skills

`observability-instrumentation` (new response field and notification type), `code-simplification` (one picker
component for providers and accounts).
