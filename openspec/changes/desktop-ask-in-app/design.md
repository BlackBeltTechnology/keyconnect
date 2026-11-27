# Design

Mockups: `mockups/ask-in-app/index.html` (accepted: A, +1, +2, 0, 1, 2, 4, G1, G2, M1-M4, T; each in dark and light with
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

**Non-Goals:** changing routing, the spare tokens' position (stays last, not movable; options G3/G4 rejected),
quota or gift rules; the web client (asking stays desktop-only).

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
7. **One team per person stays.** For `group_state` `none`/`many` (from `/api/app/me`) the view renders the notice and skips the group routes, so no 403 reaches the user. Several teams per person is out of scope (own change if ever wanted).
8. **Text cuts** exactly as listed in the mockups' "Text cut" columns (row T and each screen).

## Risks / Trade-offs

- [Sweeper cost] one queue evaluation per user with the pref on per tick; the tick already loads gifts and usage;
  bounded by group size. Measure tick time in the L2 test with 50 users.
- [Less text] new users lose "It comes out of what others may use" on the ask card; the bar key ("Others stop at
  N%") still shows it on the owner's card.
- [Percent left for the group vs. for me] the list shows the group's room, not the caller's fair split; simpler and
  stable; the fair split still decides routing.
