# server/api/tests/unit/sharing (WP-sharing)

L1 tests for sharing. Postgres via Docker (skipped without it), fakeredis with Lua, fake clock.

| File | Purpose |
|---|---|
| `conftest.py` | `pg_base_url`/`pg_url`, `clock`, wired sharing `deps` (users in `g-platform`, `olga` in `g-data`), `world` helpers (`rules`, `account`, `gift`), `api` client with `as_(user)`. |
| `test_sharing_events.py` | `notify.emit` (dedupe, publish after commit only), `/api/app/events` poll + resync, SSE replay/live/heartbeat/resync/revoke/group move. |
