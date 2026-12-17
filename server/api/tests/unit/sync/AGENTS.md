# server/api/tests/unit/sync (WP-sync)

L1 tests for identity and litellm_admin. Postgres via Docker (skipped without it), fakeredis, fakes.

| File | Purpose |
|---|---|
| `conftest.py` | `pg_base_url` (session Docker Postgres 18), `pg_url` (fresh DB at head), `sessions`, `redis` (fakeredis), `fake_litellm` (`FakeLiteLLM`: keys/teams/users, `router_settings`, `guardrails`, `fail[path]`, `fail_n[path]`, deleted-key record on `/key/info`, 404 delete of a missing key, `writes(path)`), `litellm`, `keycloak` (`FakeKeycloak.group/user/down`), `sync`. |
| `test_keycloak_user.py` | `KeycloakAdmin.user` reads `keyconnect.homeGroup` (blank = none). See change: ask-in-app. |
| `test_sync_rules.py` | Sharing rules validation (5.12, 5.83) incl. `sortKeys`/`spareOrder`, HMAC verify (5.36), `derive_state`. |
| `test_sync_membership.py` | Teams, keys, suspend/restore, move, disable, replay, subgroup, group delete, rules alert, rehydrate, revoke idempotent / LiteLLM down. Home group: keeps keys with a second group, lost ask-only group -> `end_ties_with` only, attribute removed -> suspended, home change = group change. |
| `test_sync_bounds.py` | Sync stores lowered sharing rules and clamps limits/gifts through `sharing.apply_bounds` (5.14, 5.86); unchanged/invalid rules do not clamp. |
| `test_sync_events_route.py` | `/internal/keycloak-events`: signed event re-reads the user, unsigned/tampered 401 + log, group events resync, unset secret rejects. |
| `test_sync_seats.py` | Seats: 5th admin seated, 6th refused until #2 loses the role, failed delete blocks the next seat (G40), members never users. |
| `test_sync_reconcile.py` | Reconcile: rpm restore + actor attribution (±2 min / unknown), admin unblock reverted, deleted key revoked not recreated, revoked key still in LiteLLM re-blocked + deleted, foreign key/team blocked + alert, clean state no writes. |
| `test_sync_keys_route.py` | `/api/web/access`, `/api/web/keys` list/create/revoke (overridden principal): sk-kc- secret once, prefix only listed, 403 without one group, foreign key 404, duplicate name 409 (case-insensitive, per user, freed by revoke), concurrent double submit = one key, DB unique index backstop + race loser's key deleted, revoke = delete idempotent (one block, one delete, not listed, row revoked), block failing 503 stays active, answers before a slow delete, background delete retried / already-deleted done. |
| `test_sync_route_table.py` | Route-table enumerations: no mutating route for users/groups/roles (5.87), versions incl. web client calls (5.88), settings (5.89). |
| `test_sync_deployments.py` | Deployment reconcile: kc_* fields + quiet pass (5.76), kc_owner restore, admin disable a/b vs own logged pause (5.78), re-enable, own pause written, 2/10 removed + failed creation retried + never recreated (5.77, 5.79), 3/10 recreated + alert, `/model/info` 500 (5.80), foreign (5.82). |
| `test_sync_guard.py` | Model group guard (5.90, 5.91): cross-family alias/fallback + masking guardrail disabled, logged, audited, alerted; same-family, bare alias, logging-only untouched; second pass quiet. |
