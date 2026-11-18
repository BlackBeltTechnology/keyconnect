# WP-web build log

## Done (ticked)
11.1, 11.2, 11.5, 11.7, 11.8, 11.10, 11.11, 11.12, 11.14, 11.15, 11.19, 11.24, 11.25, 11.30, 11.35, 11.37, 11.38, 11.42; run 2: 11.29, 11.39; run 3: 10.24, 11.3, 11.4, 11.6, 11.9, 11.13, 11.18, 11.20, 11.21, 11.23,
11.27, 11.31, 11.32, 11.33, 11.36 (10.24/11.27 were WP-theme's leftovers).

- `server/web`: mockup ported 1:1 (tokens, base, components CSS, components, charts, format, html) with history
  routing, an API client (`src/api/client.js`) over every `/api/web/*` route in `server/api/openapi.json`, and a
  stateful mock API (`src/api/mock.js`) shared by vitest and Playwright. Inline styles became classes
  (`public/styles/app.css`) or CSSOM (`lib/dom.js`); verified under a strict CSP in e2e. Entry bundle `/js/app.js`.
- Tests: vitest 32 (`npm test --prefix server/web`); Playwright `web.spec.ts` + `smoke.spec.ts` 81 passed, 6 skipped
  (E401 needs the BFF) over light/dark/contrast, axe wcag2a/aa/21aa/22aa clean on all 8 pages and states;
  `tests/integration/test_web_stack.py` 2 passed, 1 skipped.

## Not done, in order (after run 3)
1. 11.34 (P407): `tests/integration/test_web_perf.py::test_p407_*` is a strict xfail: Overview (group, 30d) over 1M
   `request_events` takes ~8 s warm, 75 s cold (cost 5 s, performance 14 s). WP-kpi must speed the queries
   (rollups / covering indexes); then drop the xfail and tick.
2. 11.41 (X401, LiteLLM 500 on revoke): use WP-accounts' `tests/integration/fault_litellm.py` (+ `accounts_compose.yaml`
   overlay, uncommitted at run 3) to fail `/key/delete` with 500; assert 503, key still `active` in `/api/web/keys`,
   and `/v1/models` with the key still 200. L1/L3 UI half already tested.
3. 11.22 (E426 model insight + room): needs `accounts` rows (group, deployment_id, models), the redis-kc ledger
   (`kcfixtures.KcWorld.account`) and a `model_insight` cache row; assert `/api/web/kpi/performance` room on exactly
   the 2 own-group accounts and `/api/web/kpi/model-insight` nulls for the unmatched model.
4. 11.16 / 11.17: `/api/web/downloads` and `/updates/<v>/...` still 501 (WP-release).
5. 11.40 manual review vs `mockups/web` (screens: system requirements, Outside KeyConnect, chat completions list,
   verify commands, devices list, "You have no group", model insight, Updates line).

## Run 3 notes
- L2: `tests/integration/test_web_session.py` (8), `test_web_perf.py` (2 + 1 xfail), `test_theme_remember_me.py` (2),
  `test_web_stack.py` (3). They import WP-websec's `Browser`/`admin`/`desktop_token` from `test_websec_bff`.
  `reset_signin_limit()` clears `kc:api:rate:signin:*` before each sign-in (one client IP for every test).
  `make_user` gets a fresh admin token per user (master tokens live 60 s; long tests outlived the module token).
  E423 and P407 seed `request_events` / `LiteLLM_SpendLogs` with `psql` via `docker compose exec postgres`.
- L3: `signedIn` is real now (`/metrics` -> `/api/web/auth/login` -> keyconnect realm form -> `/metrics`); global setup
  seeds ana in group `platform` of the `keyconnect` realm (the `kc-e2e` realm is gone). The `context` fixture clears
  the sign-in limit before every `/api/web/auth/login` (3 parallel projects, one IP). `mockApi` no longer falls
  through to the real API: it always answers `/api/web/*` (except sign-in) from the shared mock; session tests
  (E401, F403, smoke fixture) do not use it. Playwright 123 passed (smoke + web + theme, 3 projects).
- Bug fixed: parallel 401s (me + page data) started two sign-in navigations and the second aborted the first;
  `signIn()` now runs once per page load (`browser.leaving`; harness resets it). vitest 33.
- theme.spec.ts: 10.23 now starts at `/api/web/auth/login` (canary user in the keyconnect realm, ends on
  `/metrics`); OTP test waits for `load` before the first submit (login.js's client-side check raced, ~1 in 3 runs).
- 10.24 is also covered by WP-websec's `test_timeouts_are_kept_on_the_server`; the WP-theme module adds the
  remember-me checkbox (asserts `KEYCLOAK_REMEMBER_ME`) and the silent re-auth.
- Running `test_web_*` right before `test_websec_bff` can 429 the latter's sign-ins (same per-IP window; it has no
  reset). Wait 60 s between them or run websec first.

## Decisions (record for reviewers)
- 11.29 split: axe on login, OTP and wrong-password in 3 themes runs in WP-theme's `theme.spec.ts` (10.4, 11.28,
  11.43); `web.spec.ts` adds axe + no-U+2014 + badge rule on the `keyconnect` realm's login and wrong-password states
  and a static check that the theme templates/messages hold no U+2014 (covers the OTP copy).
- Login-page tests (E436, F408) open the `keyconnect` realm through `kc-web` with a fixed PKCE challenge; the code is
  never redeemed, so they do not need the BFF.
- History-path fallback (`/metrics/cost` → index.html) is not served by keyconnect-api yet (`app.py`, WP-websec):
  `StaticFiles(html=True)` 404s nested paths. e2e substitutes index.html for 404 page documents (`web-api.ts`).
  WP-websec must add the SPA fallback for the 8 paths (and "Page not found" stays client-side).
- e2e `mockApi` (run 3): always the shared mock for `/api/web/*` (UI on fixed data); real-session behaviour is
  covered by the session tests and by L2.
- Admin "Group filter" options come from an optional `Me.groups` (admin only, `[{id, name}]`), not in the frozen
  `Me` model. Ask WP-websec to add it (additive); without it the filter shows only "All groups".
- `Downloads` has no SHA256SUMS URL: the client uses `sha256sums_url` if present, else `/updates/<version>/SHA256SUMS`.
  The public key link is `gpg_public_key_url`. Ask WP-release to add `sha256sums_url` (additive) or confirm the path.
- Server address (API access, Desktop app, Open in app) comes from `/api/web/access` `base_url` minus `/v1`
  (server config, never the request host).
- KPI shapes differ from the mockup: Cost by provider is a bar list (API gives totals, no series); Reliability drops
  the sticky-routing chart (API gives `sticky_rate` only); Latency/TTFT charts show p50 only (one series each).
  Performance shows model insight in one column plus "Your room" per account.
- Device revoke toast says "within 5 minutes" (spec: access token lifetime), not the mockup's "within a minute".
- Snippets: Codex and SDK carry a comment naming `$KEYCONNECT_API_KEY` so every snippet uses the literal (E416).
- `expectAccessible` (shared fixture) now waits for finite animations and adds `wcag22aa` (spec: WCAG 2.2 AA);
  `theme.spec.ts` still passes.

## Known failures (not WP-web)
- `uv run ruff format --check server tests`: 11 files of other WPs would be reformatted.

## State at end of run 2 (historical)
- No WP-websec/WP-kpi/WP-sync/WP-release route had landed (all `/api/web/*`, KPI and release routes still 501), so
  every remaining 11.x task is blocked on another WP except 11.40 (manual, for a human reviewer). Resume when
  `git log -- server/api/src/keyconnect_api/auth.py server/api/src/keyconnect_api/routes` shows their work.
