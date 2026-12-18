# identity (WP-sync)

KeyConnect-owned membership records, membership service, LiteLLM convergence and reconcile, redis-kc mirror
(specs membership, identity, litellm-admin). Group, status and roles are always read from here, never from token
claims or Keycloak.

| File | Purpose |
|---|---|
| `__init__.py` | Package marker. |
| `realm_cleanup.py` | One-time Keycloak cleanup (job `realm-cleanup`, realm-sync module): deletes realm roles `keyconnect-admin`/`keyconnect-group-admin` and client `kc-sync`, marks existing users' email verified only while registration is off; idempotent, 404 realm = nothing. See change: keyconnect-owns-membership. |
| `rules.py` | `keyconnect.sharing` validation: `DEFAULTS` (realm defaults), `parse(raw, last_valid)` -> `Parsed(rules, error)`; any invalid value keeps the last valid rules; `sortKeys`/`spareOrder` (`SORT_KEYS`, `DIR_KEYS`, `RANK_KEYS`, `PLAN_TYPES`): 1..6 distinct allowed keys, dir or rank list. See change: group-admins-and-admin-plugin. |
| `cli.py` | `run(argv)`: `jobs membership <op>` (user, group-create/rename/delete, home, ask-add/remove, grant/revoke, suspend/restore, rules, show) as membership-service calls, actor/source `cli`; JSON out. Stack-test and operator seam. See change: keyconnect-owns-membership. |
| `membership.py` | `MembershipService`: one audited call per change (`create_group`/`rename_group`/`delete_group`, `set_home`, `add_ask_only`/`remove_ask_only`, `grant`/`remove_role`, `suspend`/`restore`, `set_rules`, `signed_in` + first admin); rows + audit in one transaction, then effects (`tenancy`, keys, redis-kc, sessions hook, seats); failures -> pending; lockout guard `LAST_ADMIN` ("Appoint another admin first", pg advisory lock). `Actor(user_id, source)`. See change: keyconnect-owns-membership. |
| `store.py` | Membership records (users, memberships home/ask_only, roles): `snapshot` -> `State`, `Transition` (old/new State), `resolve(user_id)` (frozen) -> `Resolved` (+`group_admin_of`, `status`), `home_group`, `ask_groups`, `active_admins`, `home_of()` SQL subquery; `sessions()`/`configure()`. See change: keyconnect-owns-membership. |
| `mirror.py` | redis-kc durable keys `kc:user:*` (same shape for the plugin: one/none, enabled = active), `kc:group:*:members`, `kc:group:*:rules` in MULTI/EXEC + `INCR kc:mirror:version` + `kc:chan:membership`; `write_user(r, u, state, old_group)`; `rehydrate` from the records sets `kc:mirror:ready`. See change: keyconnect-owns-membership. |
| `tenancy.py` | Effects outside identity: `sharing.end_ties` / `end_ties_with` (ask-only group lost) / `apply_bounds` / `notify.emit` (looked up at call time); own accounts `pause_owned`/`resume_owned`/`move_owned` (`paused_by=keyconnect`), `remirror` rewrites touched accounts' redis-kc copy after the commit. |
| `sync.py` | `Sync(ll, redis, sessions)`: LiteLLM write `lock`, `purge` of revoked keys, `seats()`, `reconcile()`, `converge_user` (keys to home team or blocked), `converge_group` (team + rules mirror / drop), `mirror_user`, `retry_pending` (`membership_effects_pending`), `converge_all`, `tick`/`run_forever` (5-minute reconcile, no Keycloak); `pending(...)` records a failed effect. See change: keyconnect-owns-membership. |
| `service.py` | Process wiring: `get()` Sync from settings, `membership()` -> `MembershipService` (lazy Sync), `set_sync()` / `set_end_sessions()`, `start()` (rehydrate, then 5-minute reconcile) / `stop()`. See change: keyconnect-owns-membership. |
