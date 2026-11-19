# identity (WP-sync)

Membership store, Keycloak admin client, 5-minute sync, event handling, redis-kc mirror (specs identity,
litellm-admin). Group and role are always read from here, never from token claims.

| File | Purpose |
|---|---|
| `__init__.py` | Package marker. |
| `groups.py` | `derive_state(paths)` -> (`one`/`none`/`many`, group id); a subgroup also counts its parents. |
| `rules.py` | `keyconnect.sharing` validation: `DEFAULTS` (realm defaults), `parse(raw, last_valid)` -> `Parsed(rules, error)`; any invalid value keeps the last valid rules. |
| `signature.py` | `sign`/`verify` HMAC-SHA256 `X-KeyConnect-Signature: sha256=<hex>`, constant-time. |
| `keycloak.py` | `KeycloakAdmin` (client credentials `kc-sync`, read-only): `groups()` -> `GroupSnap`, `user_ids()`, `user(id)` -> `UserSnap` (enabled, admin via effective realm roles, direct group paths) or None; `KeycloakUnavailable`. |
| `store.py` | `resolve(user_id)` (frozen) -> `Resolved`; `apply_group`, `apply_rules`, `mark_groups_deleted`, `apply_user` -> `Transition`; `sessions()`/`configure()` process session factory. |
| `mirror.py` | redis-kc durable keys `kc:user:*`, `kc:group:*:members`, `kc:group:*:rules` in MULTI/EXEC + `INCR kc:mirror:version` + `kc:chan:membership`; `rehydrate` sets `kc:mirror:ready`. |
| `tenancy.py` | Effects outside identity: `sharing.end_ties` / `apply_bounds` / `notify.emit` (looked up at call time); own accounts `pause_owned`/`resume_owned`/`move_owned` (`paused_by=keyconnect`), `remirror` rewrites touched accounts' redis-kc copy after the commit. |
| `sync.py` | `Sync(kc, litellm, redis, sessions)`: `user(id)` re-read + effects (keys move/block/unblock/revoke, ties, accounts, audit) then mirror + pub/sub, seats on role change; `purge(*hashes)` background `/key/delete` of revoked (blocked) keys outside the lock, 5 attempts with backoff (`purge_backoff_s`), `drain()`; `groups()` (rules, alerts, teams, deletions); `group_members_resync`; `seats()`; `reconcile()` (then purges `pending_delete`); `full()`; `run_forever(300 s, retry 30 s)` = full + reconcile. |
| `service.py` | Process wiring: `get()` builds the `Sync` from settings, `set_sync()` for tests, `start()` (rehydrate mirror, then 5-minute loop) / `stop()`, registered in `services.py`. |
