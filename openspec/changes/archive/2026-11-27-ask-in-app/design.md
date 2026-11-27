# Design

Mockups: `mockups/ask-in-app/index.html` (accepted: A, +1, +2, 0, 1, 2, 4, G1, G2, M1-M5, T; each in dark and light with
the text cut beside it), `mockups/ask-in-app/v1.html` (first version, all ideas incl. B, 3, G3, G4 not taken).

## Context

Code facts (see proposal for the why):

- `client/ui/js/app.js`: `accountsScreen` returns "No accounts yet" before `chainCard` when the user has no accounts
  and no gifts; "Ask someone in <group>" (`otherRow`, data `state.askable` from `GET /api/app/group/accounts`) is at
  the bottom of Accounts; `requestsScreen` has no way to ask; the ask sheet (`sheet()` type `request`) opens from a
  row only; `providerList` + the connect sheet are the picker with search we reuse.
- Server: `GET /api/app/queue` returns `{items: [{kind: own|gift|spare, ...}]}` only; `sharing.views.askable` lists
  askable accounts with the reason; `sharing.store.room(session, account, rules)` computes headroom per window.
- Notifications: the shell raises system notifications from app events (`notify::should_notify`, prefs from
  `/api/app/me`). "Gift almost gone" is server-driven: the sweeper (`sweep.tick` -> `gifts.check_almost_gone`)
  emits an app event once per window, deduplicated by `notify.emit(..., dedupe_key=...)`.

## Goals / Non-Goals

**Goals:** ask from the Asks tab with a searchable picker; show what the spare tokens contain, also with no
accounts; tell the user when running low, in the popover and as a notification; less text.

**Non-Goals:** the spare tokens' position (stays last, not movable; options G3/G4 rejected); using another group's
spare tokens in any form; changing quota or gift arithmetic; the web client (asking stays desktop-only); team-to-team
links (per-person ask-only membership only).

## Decisions

1. **One picker component.** Extract `pickerSheet({title, label, placeholder, groups, empty})` from the connect
   sheet; `providerList` and the new `accountList` produce the groups. Search filters on name + owner + provider.
   *Why:* the user asked for the same component; one place for search, focus and keyboard behaviour.
2. **Spare tokens contents from the queue response.** `Queue` gains `spare: [{account_id, label, provider_name,
   owner, left_pct | null, needs_sign_in}]` built in `sharing.views` from group accounts with `sharing_enabled`,
   excluding the caller's; `left_pct` = min over windows of `store.room` for the group lane. *Alternative:* reuse
   `/api/app/group/accounts`; rejected: that list means "can take gifts", not "is in the spare tokens".
3. **Running low is one server rule, used twice.** `sharing.rules.running_low(items)` takes the queue items before
   the spare tokens with their percent left, window label and reset, and returns `None`, `low(pct, window, reset)` or
   `out`. `GET /api/app/queue` returns it as `low`; the view shows the banner from it (dismissal kept in
   `localStorage` keyed by window + reset). The sweeper calls the same rule per user with `running_low` on and emits
   `queue.low` / `queue.out` with `dedupe_key=f"low:{user}:{window}:{reset}"` (and `out:...`), so at most one per
   window; the shell maps them to the two notifications. *Why:* the banner and the notification can never disagree,
   and the once-per-window rule reuses the outbox dedupe like "gift almost gone".
4. **Prefs.** `NotificationPrefs.running_low: bool = True`; desktop `notify::Prefs` and the setup/Settings switch
   list gain "Running low".
5. **Asks tab layout.** Sections in order: "Ask someone in <group>" (with "+ Ask"), "People asking you", "You
   asked"; the last two hidden while empty. The Accounts tab loses the ask list.
6. **Big teams.** Lists show the 3 with the most room; the picker carries everything (sorted by room, scrolling grid, count in the heading). The spare tokens' "<N> more" opens the same picker sheet read-only. Sorting uses the `left_pct` the server already returns (askable: room to ask; spare: room for the group).
7. **Text cuts** exactly as listed in the mockups' "Text cut" columns (row T and each screen).

8. **Home group from a Keycloak user attribute.** `KeycloakAdmin.user(id)` also reads `keyconnect.homeGroup`
   (declared in the realm's user profile, admin view/edit only, shipped in the realm file and applied by realm-sync);
   `groups.derive_state(paths, home)` returns `one` with the home group id when the attribute names one of the user's
   direct groups, otherwise today's `none`/`many`. Ask-only groups are not stored separately: they are the user's
   other direct `memberships` while the state is `one` (`identity.store.ask_groups`, `sharing.store.ask_groups`).
   The plugin needs no copy of them (routing follows gifts only), so the redis-kc user mirror is unchanged.
   *Alternatives:* a naming convention ("design/guests"), rejected: subgroups already mean "two groups"; team-to-team
   links, rejected for now: per person is what was asked and needs no new admin surface; a `users.ask_group_ids`
   column, dropped in implementation: `memberships` already holds the same facts.
9. **Who may ask whom.** Linked = the owner's home group is in the asker's ask-only groups, or the asker's home group
   is in the owner's ask-only groups. `asks.create` and `gifts.create` check "same home group or linked"; the
   owner's group rules apply. `views.askable` returns home-group accounts plus linked accounts with `group_name` and
   `ask_only: true`.
10. **Ties.** `tenancy`/`ties.end_ties` gain a narrow variant `end_ties_with(user, group)`: ends gifts and closes
   asks between the user and that group's members who are no longer linked; called per `Transition.lost_ask`.
11. **Routing.** The snapshot script loads `group_accounts(home)` plus the accounts behind the caller's `gift:` queue
   items (`kc:gift:<id>` `account_id`); routing keeps the `group_id == home` filter for own, limit,
   leftover and spare lanes and admits a foreign account only through the caller's gift lane. Pins to a foreign
   account follow the same rule (pinned conversations keep their account only while the gift lives, re-checked as a
   gift: a foreign pin does not taper past the gift).
12. **Usage and KPIs.** A request through a cross-group gift counts in the caller's home group (requests) and in the
   owner's account usage (as every gift today); no group sees the other group's KPIs.

## Risks / Trade-offs

- [Tenant isolation relaxed] a gift is now the only path across groups; enforced in four places (asks/gifts create,
  gate, routing, views). Doubt review and a security test matrix (not linked, unlinked mid-gift, home changed,
  foreign spare never used) before merge.
- [Snapshot cost] one extra HGETALL per foreign gift per request; bounded by the caller's gifts (typically < 5).

- [Sweeper cost] one queue evaluation per user with the pref on per tick; the tick already loads gifts and usage;
  bounded by group size. Measure tick time in the L2 test with 50 users.
- [Less text] new users lose "It comes out of what others may use" on the ask card; the bar key ("Others stop at
  N%") still shows it on the owner's card.
- [Percent left for the group vs. for me] the list shows the group's room, not the caller's fair split; simpler and
  stable; the fair split still decides routing.

## Implementation notes

- The queue percentages (`sharing/low.py`) read redis-kc through the plugin's `state.load`, so the app's numbers and
  routing agree; the sweeper's running-low check reads the stored queue without taking the user row lock.
- In the "more than one team" state `/api/app/accounts` also answers 403, so the app hides the account list too (the
  mockup's M4 "Paused" own account is not shown).
