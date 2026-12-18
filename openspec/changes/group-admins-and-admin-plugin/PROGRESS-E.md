# Stream E progress (shared providers, built-plugin spare tokens switch, built-plugin visual loop)

Branch `work/ga-e-shared`, test slot 3, migration `0021e` (`0022e` unused).

## Status
- Done: 8.2 (shared providers, D18), 9.2 (built plugin switch), 8.4 (visual loop on the built pages).
- Open: 8.2a (per-group cap editor in the plugin UI: API done, needs a mock addition and approval).

## Interfaces for other streams
- `accounts.shared`: `connect(deps, actor, provider_id, values, weekly_budget_usd, group_cap_pct)`,
  `set_caps(sessions, redis, actor, account_id, {group_id|"*": pct|None})`, `effective(caps, group_ids)`,
  `live_groups(session)`, `mirror_caps(session, redis)` (call after anything that adds or deletes a group outside
  `Sync.converge_group`), `group_spend(session, account_ids, since)`.
- `GET /api/web/accounts` rows carry `shared_all` (true: "Shared with all groups", no owner, no `managed_by`); listed
  for a group only while it has a cap above 0. Stream A's "My group" account list can show them from this field.
- `accounts.scope.check_realm_admin`; `check_account` of a shared provider is realm admins only (403).
- Gateway: lane `shared:<group>`, `Source.SHARED` ("shared") in request events; redis-kc keys `shared_caps`,
  `shared_spend`; `kc_view` ARGV has `group_id` before the deployment ids.
- Scorer: `node mockups/admin-surfaces/score/score-plugin.mjs` after `npm run build --prefix server/web`.

## Log
- Pre-existing failures (not E): `ops/deploy` `test_index_links_every_example_and_the_spec_lists_them`; flaky under
  xdist `server/plugin/tests/unit/test_gemini_code_assist.py::test_raw_events_reach_log_post_api_call` (passes alone).
- `ops/.env` of this worktree lacked `LITELLM_SALT_KEY`: `ops/dev-env.sh` appended it before slot 3 came up.
