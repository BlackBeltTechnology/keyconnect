# sharing (WP-sharing)

share-requests and the sharing half of quota: asks, answers, rolling gifts (percent or USD per rolling
7 days), queue, owner sharing settings, lowered-bound clamps, the `app_events` outbox behind
`/api/app/events`. Postgres is the record; every change re-mirrors redis-kc after the commit through
WP-gateway's `Ledger.mirror_apply`. Tests: `server/api/tests/unit/sharing/`.

| File | Purpose |
|---|---|
| `__init__.py` | Cross-WP entry points: frozen `end_ties`; `end_ties_with`, `account_gone`, `refresh_queue`, `apply_bounds`. |
| `service.py` | `Deps(sessions, redis, clock)`, `get()`/`set_deps()`; `start`/`stop` (rehydrate mirror, sweeper task). |
| `hooks.py` | `after_commit(session, fn, key)` (rollback drops), `settle(session)`, `drain()`. |
| `notify.py` | Frozen `emit` (insert, dedupe no-op, publish `Channel.APP_EVENTS` after commit); `since`, `resync_needed`, `latest_id`, `purge` (14 days). |
| `rules.py` | Pure rules: plan features, limit bounds, ask/gift steps and room, `room_pct` (askable sort), message cleaning, window labels, `clamp`, `normalize_queue`, `check_order`; running low: `Left`, `running_low(items)` -> `low`/`out`/None (`LOW_PCT` 15, `WINDOW_NOUN`); `Invalid`. See change: ask-in-app. `normalize_queue(..., spare_movable)` keeps the spare tokens' stored place when movable (new gift just before them when last, else at the end); `check_order(..., spare_movable)` any permutation while movable. See change: group-admins-and-admin-plugin. |
| `store.py` | Reads: group rules, provider bound, account lock, live gifts, room, windows/label, people, `group_of`; ask-only links: `ask_groups`, `linked(a, b)` (one's home is the other's ask-only group), `linked_people`. |
| `mirror.py` | redis-kc mirror of gifts, account gift sets + sharing fields, queues: `mark` (after commit), `write`, `everything`. |
| `queue.py` | `queue_items`: `ensure` (normalize + write, user row lock), `stored`, `current_sources`, `reorder` (400 unless exact permutation), `clear`. `spare_movable(session, user)` (home group's `spareMovable`), `ensure`/`reorder` honour it; `spare_last(session, group)` moves them last in every home member's queue, one audit row `queue.spare_last`. See change: group-admins-and-admin-plugin. |
| `asks.py` | `create` (all acceptance rules; another group's account only when `store.linked`, then the owner's group and rules), `said_no_recently` (24 h after "No thanks", also the askable reason), `answer` (account row lock = transactional room check; asker same home or linked), `close*`, `close_between(a, b)`, `expire_due`, notification payloads; `Refused(status, message)`. a group account (no owner) is never askable (404). See change: group-admins-and-admin-plugin. |
| `gifts.py` | `create`, `change`, `end` (audit, notify, queue, mirror), `stop`, `expire_due`. |
| `settings.py` | `save` owner sharing settings (plan features, bounds, minimum from gifts). `save` partial: None keeps `sharing_enabled` / `leftovers_enabled` (each app control saves alone). See change: group-admins-and-admin-plugin. |
| `clamp.py` | `apply_bounds(session, group_id)`: lowered highest limit / biggest gift clamp limits and newest gifts, audited and notified. `spareMovable` off runs `queue.spare_last`; group accounts (no owner) are never clamped. See change: group-admins-and-admin-plugin. `plan_clamps(session, group_id, rules)` (pure plan, `Planned`) shared by `apply_bounds` and the plugin's clamp preview (design D10). |
| `ties.py` | Frozen `end_ties` (gifts end, asks close, queue cleared, pins dropped after commit), `end_ties_with(user, group)` (only gifts/asks with that group's members no longer linked), `account_gone`, `clear_pins`. `account_gone` skips the queue of a group account (no owner). See change: group-admins-and-admin-plugin. |
| `sweep.py` | `tick` (expired asks, ended gifts, event purge, gift almost gone, `running_low`), `remirror_all`, `run_forever`. |
| `low.py` | Queue percentages from redis-kc via the strategy's `state.load`: `item_left` (own/gift left for the caller), `spare_left`/`spare` (other members' shared accounts, group room, signed-out last), `queue_extras` (`spare`, `low` for `GET /api/app/queue`), `check` (sweeper: `queue.low`/`queue.out` once per window+reset, `running_low` pref default on, read-only queue). See change: ask-in-app. |
| `views.py` | Route read models: gifts, asks (incoming with `max_give`/`room_ok`), askable accounts (home group, then linked ask-only groups' with `group_name`/`ask_only`; `left_pct` room; the reason an ask is not possible), queue items. askable rows carry the caller's `last_asked_at`; sorted latest ask first, then most room (`left_pct`), home group before ask-only groups. See change: group-admins-and-admin-plugin. |
