# server/api/tests/unit/sharing (WP-sharing)

L1 tests for sharing. Postgres via Docker (skipped without it), fakeredis with Lua, fake clock.

| File | Purpose |
|---|---|
| `conftest.py` | `pg_base_url`/`pg_url`, `clock`, wired sharing `deps` (users in `g-platform`, `olga` in `g-data`), `world` helpers (`rules`, `account`, `gift`), `api` client with `as_(user)`. |
| `test_sharing_events.py` | `notify.emit` (dedupe, publish after commit only), `/api/app/events` poll + resync, SSE replay/live/heartbeat/resync/revoke/group move. |
| `test_sharing_asks.py` | Asks and answers over the routes: amounts/steps, acceptance rules, 24 h after no, 5 open, expiry, room caps, payloads, message cleaning, audit, concurrent approvals. |
| `test_sharing_settings.py` | Sharing settings: plan features, limit and provider bounds, minimum from gifts, owner only, mirror. |
| `test_sharing_queue.py` | Queue normalize/order rules, reorder route (400, no partial apply), refresh after a new account, stop gift, gift mirror. Movable spare tokens: normalize/check with `spare_movable`, route stores spare first, 400 while not movable, turning it off moves them last (one audit row). See change: group-admins-and-admin-plugin. |
| `test_sharing_clamp.py` | `apply_bounds`: lowered highest limit / biggest gift clamp limits and newest gifts, audits, notices. |
| `test_sharing_release.py` | Unused gift released near the reset: `keyconnect_plugin.quota.gift_release` / `unused_gifts` (8.17, 8.18). |
| `test_sharing_ties.py` | `end_ties` via `identity.tenancy`, `account_gone`, sweeper tick, full re-mirror. |
| `test_sharing_gifts.py` | Gift labels, gift almost gone (setting, once per window reset). |
| `test_sharing_low.py` | Running low rule (above 15, most left, out, unknown), queue `spare` with the group room, sweeper `queue.low` once per window with group name, switch off, askable `left_pct`. See change: ask-in-app. |
| `test_sharing_ask_only.py` | Asks/gifts across ask-only groups (owner's rules, other side, not linked 404), askable linked section, `end_ties_with` ends only those ties. See change: ask-in-app. |
| `test_sharing_gate.py` | Gift/spare lanes through `keyconnect_plugin.quota` / `routing` (rolling dollar gift, duration, reserved lane, spare pick, one lane, last room). |
