# Ask in the app, ask across teams, show the group's spare tokens, warn when running low

## Why

On staging the admin opened the Asks tab and found no way to ask anyone: asking lives only at the bottom of the
Accounts tab, as a list that renders as an empty heading when nobody else shares an account. Bob, with no account and
no gifts, can already use Ben's Claude1 through the group's spare tokens, but the Accounts tab returns "No accounts
yet" before the queue is drawn, and the queue never says what the spare tokens contain. Nobody is told when their
tokens run low, which is exactly when asking matters. A team of 20 makes every list unusable. A person in two teams
loses everything (keys suspended, accounts paused, gifts ended), although what they need is to ask people in the
other team, never to use that team's spare tokens. The desktop text also explains too much.

Mockups (dark and light, with every text cut listed): `mockups/ask-in-app/index.html` (accepted version),
`mockups/ask-in-app/v1.html` (first version, rejected ideas incl. a movable group).

## What Changes

- **Asks tab**: "Ask someone in <group>" moves here from Accounts, at the top: the 3 askable accounts with the most
  room, each with Ask, "See all <N>", and a "+ Ask" header button. Empty sections are hidden; with nothing to ask for
  it says "Nobody in <group> is sharing yet." (mockup A, 0, M1).
- **Ask picker**: "+ Ask" opens "Ask for tokens", the same component as "Connect an account": "Search accounts"
  (account name, owner or provider), "Shared with you · <N>" sorted by room with the grid scrolling under the search,
  one "<group> · ask only" section per ask-only group, unavailable accounts greyed with the reason. Picking one shows
  "Ask <first name>" with Every <window>, How long, Message (optional), Back and Send (mockup +1, +2, M2, M5).
- **Group's spare tokens**: the queue item opens to list its accounts (account, owner, room for the group; top 3 and
  "<N> more") and is shown to people with no accounts and no gifts, with "Ask for tokens" and "Connect" (mockup G1,
  G2, M3). The pool stays last and not movable.
- **Running low**: when the best item before the spare tokens has 15% or less left, Accounts shows "<N>% left this
  <window>" with Ask and dismiss, and the app sends one notification per window (and one "Out of tokens"), behind a
  new notification switch "Running low" (mockup 1, 2, 4).
- **Ask across teams (identity)**: a user attribute `keyconnect.homeGroup` names the home team of a user in several
  Keycloak groups; the others become ask-only: asks and gifts both ways with their members, never their spare tokens.
  Without the attribute, two groups still suspend the user as today. Losing an ask-only group ends only the ties with
  it. Routing and the gate serve another group's account only for a gift the caller received.
- **More than one team without a home**: the app explains it instead of showing 403s (mockup M4).
- **Less text**: the cuts listed in mockup row T and per screen.
- **Server**: queue response gains the spare tokens' accounts and `low`/`out`; askable accounts gain their room and
  include ask-only groups; notification prefs gain `running_low`; the sweeper emits `queue.low`/`queue.out`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `identity`: home group and ask-only groups; isolation and "exactly one group" rules adjusted.
- `share-requests`: asks and gifts across ask-only groups, ties ending, spare tokens list, running low, askable room.
- `quota`: the gate serves another group's account only for a gift received.
- `gateway-runtime`: routing considers accounts behind received gifts from ask-only groups.
- `desktop-client`: Asks tab, picker (with ask-only sections), spare tokens contents, big teams, running low,
  more-than-one-team notice, notifications, shorter text.

## Impact

- `server/api`: identity (`groups.derive_state`, Keycloak user attribute, store, mirror), sharing (views, rules,
  asks/gifts group checks, ties, sweep), routes + `openapi.json`, notification prefs.
- `server/plugin`: snapshot loads accounts behind the caller's gifts from other groups; routing allows them only as
  gift lanes.
- `client/ui/js/app.js`, `client/e2e/view.spec.ts`, `client/src-tauri` (notify, shell), desktop codegen.
- Keycloak: the attribute is set by admins in the admin console (documented in `docs/deploy.md`).

## Discipline Skills

`security-hardening` (tenant isolation relaxed for gifts across groups), `doubt-driven-review` (identity and routing
rule change before it stands), `observability-instrumentation` (new events, cross-group gift audit),
`performance-optimization` (snapshot load per request), `code-simplification` (one picker component).
