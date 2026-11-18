# sharing (WP-sharing)

share-requests and the sharing half of quota: asks, answers, rolling gifts (percent or USD per rolling
7 days), queue, owner sharing settings, lowered-bound clamps, the `app_events` outbox behind
`/api/app/events`. Postgres is the record; every change re-mirrors redis-kc after the commit through
WP-gateway's `Ledger.mirror_apply`. Tests: `server/api/tests/unit/sharing/`.

| File | Purpose |
|---|---|
| `__init__.py` | Cross-WP entry points: frozen `end_ties`; `account_gone`, `refresh_queue`, `apply_bounds`. |
| `service.py` | `Deps(sessions, redis, clock)`, `get()`/`set_deps()`; `start`/`stop` (rehydrate mirror, sweeper task). |
| `hooks.py` | `after_commit(session, fn, key)` (rollback drops), `settle(session)`, `drain()`. |
| `notify.py` | Frozen `emit` (insert, dedupe no-op, publish `Channel.APP_EVENTS` after commit); `since`, `resync_needed`, `latest_id`, `purge` (14 days). |
| `rules.py` | Pure rules: plan features, limit bounds, ask/gift steps and room, message cleaning, window labels, `clamp`, `normalize_queue`, `check_order`; `Invalid`. |
| `store.py` | Reads: group rules, provider bound, account lock, live gifts, room, windows/label, people, `group_of`. |
| `mirror.py` | redis-kc mirror of gifts, account gift sets + sharing fields, queues: `mark` (after commit), `write`, `everything`. |
| `queue.py` | `queue_items`: `ensure` (normalize + write, user row lock), `reorder` (400 unless exact permutation), `clear`. |
| `asks.py` | `create` (all acceptance rules), `said_no_recently` (24 h after "No thanks", also the askable reason), `answer` (account row lock = transactional room check), `close*`, `expire_due`, notification payloads; `Refused(status, message)`. |
| `gifts.py` | `create`, `change`, `end` (audit, notify, queue, mirror), `stop`, `expire_due`. |
| `settings.py` | `save` owner sharing settings (plan features, bounds, minimum from gifts). |
| `clamp.py` | `apply_bounds(session, group_id)`: lowered highest limit / biggest gift clamp limits and newest gifts, audited and notified. |
| `ties.py` | Frozen `end_ties` (gifts end, asks close, queue cleared, pins dropped after commit), `account_gone`, `clear_pins`. |
| `sweep.py` | `tick` (expired asks, ended gifts, event purge), `remirror_all`, `run_forever`. |
| `views.py` | Route read models: gifts, asks (incoming with `max_give`/`room_ok`), askable accounts (with the reason an ask is not possible), queue items. |
