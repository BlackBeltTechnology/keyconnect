# litellm_admin (WP-sync)

LiteLLM management API use (spec litellm-admin, identity): teams, member keys, admin seats, reconcile.
Only public management endpoints, never LiteLLM's database (spike 2.12).

| File | Purpose |
|---|---|
| `__init__.py` | Package marker. |
| `client.py` | `LiteLLM(base_url, master_key)`: reads (`key_info`, `list_keys`, `list_teams`, `list_models`, `list_users`) and logged writes (`delete_key` 600 s timeout; `write` -> one `litellm_write_log` row, field hashes incl. `model_info.kc_*`, no secrets); `key_hash`, `LiteLLMError`. |
| `teams.py` | `ensure_team(session, ll, group, teams=None)`: one team per group id (`metadata.kc_group_id`, alias = name), found again before creating. |
| `keys.py` | `create` (`sk-kc-` value checked free, verified after, rpm 120, parallel 8, `kc_user`), `revoke` (`/key/block` then Revoked; idempotent, unchanged on LiteLLM failure), `delete_revoked` (background `/key/delete`; 404 + deleted-key record = done), `suspend_user`, `move_user` (team move + unblock), `revoke_user`, `bust` (`kc:chan:keycache`). |
| `seats.py` | Admin seats: `pick` (first 5 enabled admins by grant time), `sync_seats` (deletes before creates, never > 5, `proxy_admin`, logs refusals), `seated(session, user_id)` for the gate. |
| `reconcile.py` | `reconcile(session, ll, r)`: KeyConnect keys back to desired team/limits/blocked, admin-deleted keys -> Revoked (never recreated), Revoked keys still in LiteLLM re-blocked + `pending_delete`, foreign keys/teams blocked + audit + `litellm_foreign_objects` alert; actor via `attribute()` from `gate_access_log`: exactly one admin within ±2 min, else `UNKNOWN_ADMIN` (E3017). Deployments: `deployments.py`. Missing-key revoke only for rows committed before the list fetch (`listed`); drift judged on rows read after it; `blocked` flip re-checked fresh (`_blocked_drift`) against cross-replica suspend/revoke. |
| `deployments.py` | `reconcile_deployments(session, ll, ring)`: `kc_*` drift restored + audit; `kc_status: paused` not last written by KeyConnect = admin disable (`active` again = re-enable); missing after an ok write = admin delete (`removed`, `sharing.account_gone`), failed creation recreated, > 20 % missing = all recreated + `deployments_vanished` alert; foreign DB deployments `kc_status: disabled` + audit + alert. Rows locked (SKIP LOCKED) before `list_models`: an account committed during the fetch is never missing/recreated/removed. Status notices of a group account go to its group's admins. See change: group-admins-and-admin-plugin. `desired_info` passes `shared_all` (drift on `kc_shared_all` restored) (D18). |
| `guard.py` | Model group guard, last step of `Sync.reconcile`: cross-family `model_group_alias` entries and fallback targets removed (`/config/update`), default-on masking (non-`logging_only`) guardrails `default_on: false`; each logged, audited `reconcile.guard`, alerted `model_group_guard:<kind>:<name>`; bare aliases only logged. `family(model)`. |
