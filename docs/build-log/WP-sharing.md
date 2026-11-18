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

### Next, in order
1. L2 module `tests/integration/test_sharing_api.py` on slot 3 (`ops/test-stack.sh 3 up -d --wait --build`):
   users via Keycloak admin (see `test_websec_bff.py` `user`/`desktop_token`), mirrored by the SPI; Account rows
   inserted in Postgres through `compose exec keyconnect-api /venv/bin/python -c` (pattern `test_sync_keys._py`)
   plus `kc` KcWorld deployments with the same account id; then HTTP through Caddy with desktop bearers:
   8.40 (10 approvals across both api replicas), 8.42 (parallel duplicate ask), 8.9 (other group / unknown id,
   0 SSE events), 8.46 (refresh failing), 8.44 (expired ask yes), 8.25 (`/api/web/*` sharing actions not 2xx),
   8.29 (audit rows for "No thanks" and a clamp).
2. Gateway-integrated L2: 8.3 and 8.45 (settings / stop applied on LiteLLM replica 2 1 s later: 0 calls), 8.22
   (404 / 429 Retry-After), 8.23 (order survives api + redis-kc restart: rehydrate), 8.24 and 8.43 (group
   move ends ties; 8.43 with the SPI disabled -> 5-minute sync), 8.41 (needs WP-accounts' disconnect calling
   `account_gone`).
3. Then tick 8.1, 8.2; 5.14, 5.86 once WP-sync calls `apply_bounds`.
4. 8.17, 8.18 after WP-gateway's release maths. L3 8.32-8.37, 8.39 are WP-desktop/WP-web e2e (owned ids are
   mine: write them in `tests/e2e`? no, `tests/e2e/**` is WP-web's; ask the parent). 8.38 manual.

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
