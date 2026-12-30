# Progress, stream B (LiteLLM admin plugin)

Branch `work/ga-b-plugin`, test slot 3, migration ids `0009b`, `0010b` (first on `0006`).

Tasks: 6.1, 6.2, 6.9, 6.3, 6.4, 6.8, 6.15, 6.13, 6.5, 6.6, 8.2, 8.4, 8.7, 8.8, 8.10, 8.12, plugin UI of 8.13.

## Layout

- Backend: `server/api/src/keyconnect_api/plugin/` (claim, plugin sessions, deps) and
  `server/api/src/keyconnect_api/routes/plugin.py` (router `/kc-plugin/api/*`).
- UI: separate Vite entry `server/web/plugin.html` + `server/web/src/plugin/` (ported from `mockups/admin-surfaces/js/plugin*.js`).

## Interfaces assumed from other streams (code against, stubbed in tests)

- Stream A: `keyconnect_api.mail`: `configured(settings) -> bool`, `async send(settings, to, subject, body) -> bool`.
- Stream A: `keyconnect_api.groupadmin.links` (all take the caller's session; caller commits):
  `get_max_days(session)`, `set_max_days(session, actor, days)`, `lifetimes_allowed(max_days)` (sync),
  `list_links(session, group_id, now)` (dicts: id, made_by {user_id, name, former}, created_at, expires_at, max_uses,
  uses, status), `create_link(session, actor, group_id, lifetime, max_uses, now, origin) -> (InviteLink, url)`,
  `get_link(session, link_id: UUID)`, `revoke_link(session, actor, link, now)`; KeyConnectError 422 on bad input.

## Log

- pre-existing failure (not B): ops/deploy test_index_links_every_example (all-external missing in examples README)
- 6.1, 6.2, 6.9, 6.3, 6.4, 6.8, 6.15, 6.13, 6.5, 6.6, 8.7, 8.8, 8.10, 8.12 done (see tasks.md notes); 8.13 plugin UI
  part done; 8.4 open only for the visual loop; 8.2 not started (needs migration 0009b and gateway lane work).
- Plugin backend: `keyconnect_api/plugin/` + `routes/plugin/`; UI: `server/web/src/plugin/` (entry `plugin.html`).
- Tests: L1 websec `test_plugin_*.py`; L2 `tests/integration/test_plugin_l2.py`; conformance
  `test_plugin_registration.py`, `test_litellm_write_routes.py`; L3 `plugin-built.config.ts` (no stack) and
  `plugin-stack.config.ts` (own run; resets to "no group").
- Flaky under xdist, passes alone (not B): `server/plugin/tests/unit/test_gemini_code_assist.py::test_raw_events_reach_log_post_api_call`.
