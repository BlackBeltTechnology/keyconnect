# WP-sharing build log

## Run 1 (slot 3; stack not started)

### Done (ticked)
7.5, 7.36, 7.37, 7.38, 7.39, 7.51, 8.4, 8.5, 8.6, 8.7, 8.8, 8.10, 8.11, 8.12, 8.13, 8.14, 8.15, 8.16, 8.19, 8.20,
8.21, 8.26, 8.27, 8.28, 8.30, 8.31, 8.47, 8.48 (L1, `server/api/tests/unit/sharing/`, 61 tests).

### Implemented (not ticked yet)
- Frozen `keyconnect_api.sharing.notify.emit` and `keyconnect_api.sharing.end_ties` (identity's `tenancy` picks
  them up by import; tested through `tenancy.end_ties`).
- `/api/app/events`: SSE (`Last-Event-ID` replay, live wake on `Channel.APP_EVENTS`, 30 s heartbeat, outbox read
  at each heartbeat too, `resync` when the resume id was purged, 5-minute re-check of group/role/enabled and the
  `devices` row, close on `Channel.SESSIONS`), and `?since=` JSON page. WP-desktop is unblocked.
- All sharing routes under `/api/app` (settings, gifts, stop, queue, reorder, group accounts, asks, answer).
- Clamp `sharing.apply_bounds(session, group_id)`, `account_gone`, `refresh_queue`, sweeper service (registered
  in `services._register_all`: mirror rehydrate at start, every 60 s ask expiry, gift duration end, 14-day
  event purge, gift-almost-gone check, full re-mirror).
- 8.1, 8.2 left unticked until their L2 tests pass; 5.14, 5.86 until WP-sync calls `apply_bounds` (logic passes
  in `test_sharing_clamp.py`).

### Requests to other WPs (cross-WP calls; all run inside the caller's transaction)
- **WP-sync**: after `store.apply_rules` stores new valid rules for a group in the sync, call
  `await keyconnect_api.sharing.apply_bounds(session, group_id)` (tasks 5.14, 5.86 "trigger: sync").
- **WP-accounts**:
  - disconnect / admin removal: lock the account row, set its status, then
    `await keyconnect_api.sharing.account_gone(session, account_id)` (ends gifts, closes asks; 8.41 needs the
    row lock: approvals lock the same row).
  - new own account (and status changes that remove one): `await keyconnect_api.sharing.refresh_queue(session,
    owner_id)` so it joins the queue right after the last own item; the redis-kc queue the strategy reads is
    rebuilt after the commit. (The sweeper re-mirrors every 60 s but does not add accounts to stored queues.)
  - `accounts/views.py` labels gifts with the shortest window; the spec says the longest
    (`sharing.rules.window_label`).
- **WP-gateway**: "Unused gift released near the reset" (8.17, 8.18) is not in `keyconnect_plugin.quota`: in the
  final 10% of a window, the unused gift minus what the receiver needs at their pace (gift pace from daily
  buckets, nearest-rank p90 x (1 + margin), none with < 2 completed windows) goes to the spare tokens. Needs
  a quota function + `unused_gifts` using it; WP-sharing then writes the 8.17/8.18 tests against it.
- **WP-desktop**: "no room" answers are 409 `keyconnect_conflict` with message "Not enough room left to give"
  (asks: "Not enough room to ask"), not `keyconnect_no_room` (that one is the gateway 429). Event payloads:
  `ask.received` {ask_id, asker Person, account_id, account_label, amount, unit, duration, window_label,
  room_ok, max_give, note, actions[{id yes|open|later, label, amount?}], text}; `ask.answered` yes {ask_id,
  answer, gift_id, account_id, account_label, owner Person, amount, unit, window_label, queue_position, title,
  text} / no {ask_id, answer}; `ask.closed` {ask_id, reason}; `gift.ended` {gift_id, account_id,
  account_label, reason, giver|receiver Person, text}; `gift.changed` {gift_id, account_id, amount, unit,
  reason}; `gift.almost_gone` {gift_id, account_id, window, used_pct}; `sharing.clamped` {account_id,
  limit_pct}. Control frames `resync` / `session.revoked` carry an id > every event id sent so far.

### Next, in order (updated in run 2; see "Run 2" below)
See "Run 2 > Next, in order".

### Decisions (for review)
- Clamp audit: one `audit_events` row per changed object (limit, each gift), as quota E267 ("3 audit rows")
  and "each clamp audited"; E1012 / X144 say "1 audit event" (contradiction in the test plan).
- Clamp notices: owner (limit clamped, gift ended copy) and the receivers whose gift changed or ended. X144
  lists unchanged receivers too (Ben, Cara), E1012 does not; followed E1012.
- Clamp order: gifts to the biggest gift, the limit to min(highest, provider bound), then newest gifts shrink
  by whole 5% steps; under 5% ends.
- Dollar plans: step = 5% of the weekly budget ($1.50 on $30, $5 on $100), so the route doc's "step $5" holds
  only for $100 budgets. Limit minimum from gifts converts dollar gifts to percent of the budget.
- `asks.duration` is varchar(8): "until_stopped" is stored as "until" (`rules.duration_db/api`); no migration.
- Refusals: 400 for values the rules never allow, 404 for an account outside the caller's group or unknown,
  409 for state (room, open asks, account state, expired/closed ask). Duration / amount <= 0 / unknown fields
  are FastAPI 422. A refusal still commits work done before it (expiring stale asks).
- Ask expiry is enforced at answer time and in lists even before the sweeper flips the row; expired open asks
  of the asker are flipped before the duplicate / 5-open checks (partial unique index).
- Ask to a needs-login account answers "Needs sign-in"; admin pause/disable "Paused by an admin"; any other
  non-active state (refresh failing, paused by KeyConnect) "Not available right now".
- Answer amount may be lowered, never raised above the asked amount (400).
- `GiftOut.left_pct/used_pct/reset_at` are None for now (would read redis-kc attribution); `QueueItem.new` =
  gift approved in the last 24 h.
- SSE without `Last-Event-ID` starts at the newest event (state comes from the REST calls); with an id it
  replays everything after it that is still kept.
- `app_events.created_at` uses the sharing clock (test clock in L2), so purge follows the test clock.
- Pins of a user whose ties end are dropped with `Ledger.unpin` per `kc:pin:<key_hash>:*` of the user's keys.

### Mocks to replace
None. Effects of the cross-WP calls above wait on the other WPs.

### Known failures (not WP-sharing)
- `server/api/tests/unit/accounts/test_accounts_runner.py` imports `accounts.runner` (WP-accounts in flight).
- `test_routes.py::test_stub_answers_501_with_envelope` for `/api/web/auth/gate/*` and `/internal/authz`
  answer 403 (WP-websec in flight).
- ruff: `kpi/queries.py`, `tests/unit/kpi/test_kpi_api.py` (WP-kpi in flight).

## Run 2 (slot 3)

### Done (ticked)
8.1, 8.2, 8.3, 8.9, 8.22, 8.23, 8.25, 8.29, 8.40, 8.42, 8.43, 8.44, 8.45, 8.46 (L2; 12 pass, 2 strict xfail).
- `tests/integration/test_sharing_api.py`: Keycloak users via admin REST (`Person`: kc-desktop bearer from
  `test_websec_bff.desktop_token`, waits for the SPI mirror via `/api/app/me`), accounts/state/clamp/bulk ops
  via one `compose exec keyconnect-api python -c PY <op> <json>` helper (`_py`), a second api replica via
  `compose run -d --no-deps -p 127.0.0.1:<api port + 9>:8000 keyconnect-api` (fixture `api2`).
- `tests/integration/test_sharing_gateway.py`: each account is the Postgres row + `KcWorld` deployment/hash
  under the same UUID (`World` subclass with ids as given); requests to LiteLLM replica B.

### Fixed
- Deadlock: `asks.answer` locked ask then account; WP-accounts' `disconnect` locks account then updates asks.
  Answer now peeks the ask, locks the account row first, then the ask `FOR UPDATE` (populate_existing).

### Strict xfails (flip to pass when the other WP lands; then tick)
- 8.24 `test_group_move_ends_ties_and_pins`: **WP-sync** `tenancy.move_owned` / `resume_owned` / `pause_owned`
  change accounts in Postgres only; nobody re-mirrors (`accounts.store.mirror`) after the commit, so the
  redis-kc hash and `kc:group:*:accounts` keep the old group and the gateway still serves Priya (pinned) from
  Ana's account. Request: after the sync commit, call `accounts.store.mirror` for each moved/paused account.
- 8.41 `test_yes_racing_disconnect_never_leaves_a_live_gift`: **WP-accounts** `accounts/disconnect.py` ends
  gifts/asks/queue rows itself in SQL (Postgres invariant holds: 0 live gifts in 100 races) but does not call
  `sharing.account_gone`, so `kc:gift:*` and the receiver's `kc:queue:*` keep the gift (1 of 100 left) and no
  `gift.ended` / `ask.closed` events go out. Request: replace the inline updates with
  `await keyconnect_api.sharing.account_gone(session, account_id)` after setting the status (row is locked).

### Decisions (run 2)
- 8.29 clamp trigger: Keycloak attribute `keyconnect.sharing` set (PUT needs the group `name`), `full_sync()`,
  then `sharing.apply_bounds` called in the container (WP-sync does not call it yet: 5.14/5.86).
- 8.41 reading: the owner's Yes (asker Tomás) and the owner's disconnect from another device race; the test
  clears the per-user API rate-limit key (`kc:api:rate:api:<uid>:cur`, 120/min) each iteration.
- 8.45 "Tomás no longer gets tokens from Claude Max 20x" is app copy: DELETE stays 204 and the giver gets no
  event on their own stop (`notify_giver=False`); the app composes it from its given-gift row (receiver name +
  account label, asserted from `GET /api/app/gifts`).
- 8.43 "5-minute sync" = `identity.service.get().full()` run in the container with `keyconnect-events`
  removed from the realm's `eventsListeners` (fixture restores it).
- Parent decision: L3 ids 8.32-8.37, 8.39 are mine as new files `tests/e2e/sharing-*.spec.ts` (desktop view
  served statically with route interception, as WP-desktop's `client/e2e/view.spec.ts`).

### Next, in order (run 2; superseded by "Run 3")
1. L3 `tests/e2e/sharing-*.spec.ts`: desktop UI is `client/ui/js/app.js` (asks/gifts/queue screens present;
   copy constants `NO_ROOM`, `FIVE_ASKS`); follow `client/e2e/view.spec.ts` + `client/e2e/playwright.config.ts`
   for serving + route interception. 8.36 (web, count + "Answer in the desktop app", 0 Yes/No buttons):
   `server/web/src/components/ui.js` `asksNote(me.open_asks)` is used in `download.js` / `metrics.js`;
   `/api/web/me` has `open_asks`; check `tests/e2e/web.spec.ts` fixtures (`tests/e2e/fixtures.ts`).
2. Tick 8.24 / 8.41 when their xfails start passing (strict xfail fails then: remove the marker).
3. 5.14, 5.86 once WP-sync calls `apply_bounds` after `store.apply_rules` (logic in `test_sharing_clamp.py`).
4. 8.17, 8.18 after WP-gateway's release maths in `keyconnect_plugin.quota` (not there yet).
5. 8.38 manual.

### Known failures (not WP-sharing, run 2)
- `uv run pytest server -q` did not finish in 15 min (some other WP's unit test hangs); sharing + sync unit
  suites pass (133). ruff: `tests/integration/{fault_litellm,test_accounts_refresh,test_gateway_degraded,
  test_kpi_api}.py`; format: 9 files of other WPs.
- Slot 3 needed `down -v`: its Keycloak had an old realm import (kc-desktop without the `basic` scope ->
  `desktop_token` skips).

## Run 3 (slot 3)

### Done (ticked)
8.17, 8.18 (L1 `server/api/tests/unit/sharing/test_sharing_release.py` against WP-gateway's `quota.gift_release` /
`unused_gifts`), 8.24, 8.41 (strict xfails XPASSed at HEAD after WP-sync's `tenancy.remirror` and WP-accounts'
`account_gone` call: markers removed, 14/14 L2 sharing tests pass twice), 8.33, 8.34, 8.35, 8.36, 8.37, 8.39 (L3).
5.14 / 5.86 were ticked by WP-sync (sync calls `apply_bounds`); `test_gifts_are_audited` (8.29) no longer calls
`apply_bounds` itself (the sync does; the `clamp` op of the `_py` helper is gone).

### L3 (`tests/e2e/sharing-*.spec.ts`)
- Desktop view: `sharing-desktop.ts` serves `client/ui` from disk on the fake origin `http://desktop.kc.test` via
  `page.route` (no web server, no config change), fake `/api/app/*`; run once (dark project), like client/e2e.
- Web (8.36): `mockApi` on the stack's web client; needs `KC_BASE_URL=http://localhost:<KEYCONNECT_HTTP_PORT>`
  (slot 3: 8510; `ops/test-stack.sh env` does not export it) besides `KC_KEYCLOAK_ADMIN_URL` for global-setup.
- Run: `eval "$(ops/test-stack.sh env 3)"; KC_BASE_URL=http://localhost:8510 npx --prefix tests/e2e playwright test -c tests/e2e sharing-`
  -> 9 passed, 12 skipped (theme projects).
- 8.35 reading: the SSE stream and `Last-Event-ID` live in the Rust core (WP-desktop); the view-level test drops
  (`kc://status` reconnecting), changes server state, resumes and emits the replayed `ask.answered` twice; the view
  reloads from REST, so one queue entry at the server's position and one "You asked" item.

### Open
- 8.32 NOT ticked: `test.fail()` in `sharing-settings.spec.ts`. **Request WP-desktop**: `say()` in
  `client/ui/js/app.js` must read "Others can use your tokens until N% are used. You are never stopped." and, with
  "Give away what I won't use" on, add " Near the reset, others may also use what you likely won't." (live, on the
  switch's input too). Today: "The other N% stay yours unless ..." (spec: must not promise a reserve). Their
  `client/e2e/view.spec.ts` 12.58 asserts the old copy. When fixed, the spec fails (expected failure passes):
  remove `test.fail()` and tick 8.32.
- 8.38 manual (OS notification Yes).
- Every other 8.x task is ticked; WP-sharing is done apart from 8.32 (waits on WP-desktop) and 8.38 (manual).

### Known failures (run 3)
- None in my area. Full `uv run pytest server -q`: 793 passed (7.5 min).

## Run 4 (slot 3, no stack needed)

### Done (ticked)
8.32: WP-desktop's `say()` (`client/ui/js/app.js`) now has the spec copy; `test.fail()` removed from
`tests/e2e/sharing-settings.spec.ts`; `sharing-settings` + `sharing-asks` pass (5/5, dark project; run with a config
copy without `globalSetup`, since these desktop-view specs never touch the stack).

### State
Group 8 is complete except 8.38 (manual-only).

### Human checklist (manual-only)
- [ ] 8.38 (#F209) share-requests "Ask and answer notifications": on macOS, Windows and Linux, with the tray app
  running and its window closed, have another user ask for 20%; click "Yes, give 20%" in the OS notification.
  Pass: the gift is created without the app window opening; note any per-OS notification difference.

## Run 4 (slot 3, combined leftovers builder)
- Gift window label: fixed on the accounts side (`accounts/views.py` uses the longest window), see WP-accounts run 8.
- Clamp audit contradiction resolved per quota spec ("each clamp audited", "both clamps are in the audit log"):
  test-plan E1012 -> "3 audit rows (1 limit, 2 gifts)", X144 -> "2 audit rows (1 limit, 1 gift)", and the task
  lines 5.14 / 5.86 the same (E267 was right). `test_sharing_clamp.py` X144 case now asserts its 2 audit actions.
  build-deviations row updated. Clamp NOTICES stay open: litellm-admin "Gifts exceed the clamped limit" notifies
  unchanged Ben, "Clamp ends a gift" does not notify Ben; code follows E1012 (changed receivers only).
