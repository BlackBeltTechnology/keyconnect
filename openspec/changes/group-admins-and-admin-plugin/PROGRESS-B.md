# Progress, stream B (LiteLLM admin plugin)

Branch `work/ga-b-plugin`, test slot 3, migration ids `0009b`, `0010b` (first on `0006`).

Tasks: 6.1, 6.2, 6.9, 6.3, 6.4, 6.8, 6.15, 6.13, 6.5, 6.6, 8.2, 8.4, 8.7, 8.8, 8.10, 8.12, plugin UI of 8.13.

## Layout

- Backend: `server/api/src/keyconnect_api/plugin/` (claim, plugin sessions, deps) and
  `server/api/src/keyconnect_api/routes/plugin.py` (router `/kc-plugin/api/*`).
- UI: separate Vite entry `server/web/plugin.html` + `server/web/src/plugin/` (ported from `mockups/admin-surfaces/js/plugin*.js`).

## Interfaces assumed from other streams (code against, stubbed in tests)

- Stream A: `keyconnect_api.mail`: `configured(settings)`, `async send(settings, to, subject, body)` (8.10 notice).
- Stream A: `keyconnect_api.groupadmin.links`: `create_link`, `list_links`, `revoke_link`, `get_max_days`,
  `set_max_days(actor, ...)`; mounted under `/kc-plugin/api` for invite links and the invite link maximum (8.13).

## Log

