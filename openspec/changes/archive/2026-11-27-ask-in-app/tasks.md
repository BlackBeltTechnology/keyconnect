# Tasks

Commands from the repo root: `uv run pytest server` (L1 Python), `npx --prefix client playwright test -c client/e2e`
(desktop view, dark/light/contrast), `cargo test --manifest-path client/src-tauri/Cargo.toml` + clippy
`--all-targets -D warnings`, L2 on a test stack (`ops/test-stack.sh`). Mockups: `mockups/ask-in-app/index.html`.

## 1. Server: spare tokens contents and running low

- [x] 1.1 Tests first in `server/api/tests/unit/sharing/`: `rules.running_low` returns None above 15%, `low(pct, window, reset)` for the item with the most left at 15% or less (8% gift + 3% own -> 8%), `out` when all are 0, ignores the spare tokens, unknown usage counts as not low. Implement. Verify: red, then green.
- [x] 1.2 Tests first: `views.queue` adds `spare` (other members' accounts with sharing on, own excluded, `needs_sign_in` for `needs_login`, `left_pct` = min over windows of the group room, never below 0) and `low`. Implement + `Queue` model fields; regenerate `openapi.json` and the desktop codegen. Verify: green; `client/src-tauri/tests/codegen.rs` green.
- [x] 1.3 Tests first: `views.askable` adds `left_pct` (room left to give, at least 0). Implement + model field. Verify: green.
- [x] 1.4 Tests first: `NotificationPrefs.running_low` default true and round trip; sweeper emits `queue.low` once per window+reset (two ticks, one event), `queue.out` once, none with the pref off. Implement in `sweep.tick` with `notify.emit(..., dedupe_key=...)` and the new `AppEventType`s. Verify: green; tick timing logged.
- [x] 1.5 L2 `tests/integration/test_queue_spare_low.py` on the test stack: Bob (no account) reads his queue with Ben's shared account and its percent; usage driven to 8% emits exactly one `queue.low` over two sweeps. Verify: green.

## 1b. Ask across teams (server)

- [x] 1.6 Tests first in `server/api/tests/unit/sync/`: `derive_state(paths, home)` -> one + ask-only list when home names a direct group; `many` without or with an invalid home; subgroup + parent with home on the child. Keycloak user snapshot reads `keyconnect.homeGroup`. Implement + `users.ask_group_ids` migration + mirror field. Verify: red, then green.
- [x] 1.7 Tests first in `server/api/tests/unit/sharing/`: ask and gift linked both ways accepted with the owner's group rules; not linked -> rejected; askable lists linked accounts with `group_name`/`ask_only`; losing an ask-only group ends only those gifts and asks; home change = group change. Implement. Verify: red, then green.
- [x] 1.8 Tests first in `server/plugin/tests/`: snapshot includes the account behind a foreign gift; routing serves it only on the gift lane, never on limit, leftover or spare lanes; foreign account without a gift never chosen; 404/429 messages unchanged. Implement in the view script + `routing.decide`. Verify: red, then green; the plugin's L1 suite green.
- [x] 1.9 L2 `tests/integration/test_ask_across_teams.py` on the test stack with Keycloak: Ana in "platform" + "design" with home "/platform" keeps her keys; asks Kenji of "design", gets 10%, a `/v1` request is served by Kenji's account within the gift; a "design" spare-only account is never used; removing "design" ends the gift only; removing the attribute suspends her. Verify: green.
- [x] 1.10 `doubt-driven-review` and `security-hardening` pass over 1.6-1.9 (isolation matrix), findings fixed. Verify: no open findings.

## 2. Desktop view

- [x] 2.1 Tests first in `client/e2e/view.spec.ts` (all three themes, axe WCAG tags): Asks tab starts with "Ask someone in team", rows "Claude1 / Ben" with Ask, "Signed out" badge, "+ Ask"; empty sections hidden; "Nobody in team is sharing yet." without "+ Ask"; the Accounts tab has no ask list. Implement `requestsScreen`. Verify: red, then green.
- [x] 2.2 Tests first: "+ Ask" opens "Ask for tokens" with "Search accounts"; "kenji" -> GPT Team + Gemini, "openai" -> GPT Team, "zzz" -> "No shared account matches"; disabled "Priya · signed out"; pick -> "Ask Ben" with Every week / How long / Message (optional) / Back / Send; Back keeps the search; Send posts the ask. Extract the shared picker from the connect sheet; connect-sheet tests stay green. Verify: red, then green.
- [x] 2.3 Tests first: spare tokens item "2 accounts" opens to "Claude1 · Ben · 54% for team" and "GLM Coding Plan · Priya · Signed out"; Bob with no accounts sees the queue with it plus "Ask for tokens" and "Connect"; with an empty pool "No accounts yet." plus both buttons. Implement. Verify: red, then green.
- [x] 2.4 Tests first: `low` shows "8% left this week" with Ask (opens the picker) and dismiss; dismiss hides it until the reset; `out` shows nothing extra in the popover. Implement. Verify: red, then green.
- [x] 2.5 Tests first: 23 shared accounts -> Asks tab shows 3 + "See all 23", picker "Shared with you · 23" sorted by room with the grid scrolling under the search, spare tokens 3 + "20 more" opening the read-only list. Implement. Verify: red, then green.
- [x] 2.6 Tests first: picker with an ask-only group shows "Shared with you" then "design · ask only"; search "kenji" leaves only that section; the spare tokens never list ask-only accounts. Implement. Verify: red, then green.
- [x] 2.7 Tests first: `/api/app/me` with `group_state` `many` (and `none`) -> "You're in more than one team" / "You're not in a team" with "Sharing is off until your admin sets one team as home.", no Ask, no queue, own accounts Paused, no group route called. Implement. Verify: red, then green.
- [x] 2.8 Text cuts (mockup row T and screens): sharing line "Group 60% · Ana 10%", "Only you", no "Used top to bottom.", no ask-card hint, ask sheet labels; update the existing view tests that assert the old texts. Verify: full view suite green in all themes.

## 3. Desktop shell

- [x] 3.1 Tests first in `tests/rules.rs`: `notify::Prefs` has `running_low` (default true); `should_notify` maps `queue.low`/`queue.out` to it; notification texts "<N>% left this <window>" / "Ask someone in <group>?" and "Out of tokens" / "Using the group's spare tokens.". Implement in `notify.rs`; the Ask action opens the popover on the picker (`kc://go` "ask"). Verify: red, then green; clippy clean.
- [x] 3.2 Setup and Settings switch "Running low" (view) saved through `PUT /api/app/me/notifications`. Verify: view test green.

## 4. Close

- [x] 4.1 Update `AGENTS.md` rows (client, sharing, identity, plugin, routes, tests) and `docs/deploy.md` (how to set `keyconnect.homeGroup`). Full L1 + L2 + view suite green; CI green on push.
- [ ] 4.2 On this Mac with staging: the desktop app as admin shows "Nobody in team is sharing yet."; signed in as Bob it shows Claude1 in the spare tokens, and Bob asks for it through "+ Ask"; admin gets the ask. (after the release: needs the released desktop app; staging server already runs this code)
