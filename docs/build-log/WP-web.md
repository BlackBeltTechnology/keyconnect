# WP-web build log

## Done (ticked)
11.1, 11.2, 11.5, 11.7, 11.8, 11.10, 11.11, 11.12, 11.14, 11.15, 11.19, 11.24, 11.25, 11.30, 11.35, 11.37, 11.38, 11.42; run 2: 11.29, 11.39; run 3: 10.24, 11.3, 11.4, 11.6, 11.9, 11.13, 11.18, 11.20, 11.21, 11.23,
11.27, 11.31, 11.32, 11.33, 11.36 (10.24/11.27 were WP-theme's leftovers); run 4: 11.16, 11.17, 11.22, 11.34, 11.41.

- `server/web`: mockup ported 1:1 (tokens, base, components CSS, components, charts, format, html) with history
  routing, an API client (`src/api/client.js`) over every `/api/web/*` route in `server/api/openapi.json`, and a
  stateful mock API (`src/api/mock.js`) shared by vitest and Playwright. Inline styles became classes
  (`public/styles/app.css`) or CSSOM (`lib/dom.js`); verified under a strict CSP in e2e. Entry bundle `/js/app.js`.
- Tests: vitest 32 (`npm test --prefix server/web`); Playwright `web.spec.ts` + `smoke.spec.ts` 81 passed, 6 skipped
  (E401 needs the BFF) over light/dark/contrast, axe wcag2a/aa/21aa/22aa clean on all 8 pages and states;
  `tests/integration/test_web_stack.py` 2 passed, 1 skipped.

## Run 4
Ticked: 11.16, 11.17, 11.22, 11.34, 11.41. Group 11 is complete except 11.40 (manual-only, for a human reviewer).
- `tests/integration/test_web_edges.py` (3): E426 room only on the 2 own-group accounts (ledger via `KcWorld.account`
  on Postgres `accounts` rows) + model insight from a seeded `model_insight`/`model_insight_map` row, nothing for
  kimi/k2; X401 `/key/delete` 500 via WP-accounts' `litellm-fault` -> 503 `keyconnect_unavailable`, key stays
  active and works on both replicas; E418 download list over a 0.8.0 + 0.9.0 volume.
- `tests/integration/web_release.py`: real installer set (gpg ed25519 key, detached `.asc`, SHA256SUMS, update
  files + `.sig`) piped as a tar into the `downloads` volume through `installers-init`, keyconnect-api recreated
  (`up --no-deps --force-recreate`) on `KEYCONNECT_VERSION=0.9.0` + a random `KEYCONNECT_DOWNLOAD_URL_SECRET`;
  `down` recreates it on `dev`. Keeps the accounts overlay when `litellm-fault` runs.
- L3 E419 on the real routes is opt-in: `KC_E2E_RELEASE=1` makes `global-setup.ts` run `web_release.py up`
  (recreating the api in every suite's global setup would disturb other WPs' stacks); skipped otherwise. The
  mock E419 test keeps the UI checks only. Fingerprint is checked against `gpg --import-options show-only` of the
  served key in a throwaway `--homedir` (the user's ~/.gnupg trustdb was corrupt).
- P407: green over WP-kpi's rollups once the seed is followed by `ANALYZE request_events` (without it p95 was
  2.7 s right after the 1M-row insert; production autovacuum analyzes). Takes ~3 min.
- E405 flake fixed: the new group reaches keyconnect-api asynchronously (event SPI); the test waits up to 15 s.
- Slot 6 run: start with the accounts overlay so X401 runs:
  `docker compose -f ops/compose.yaml -f ops/compose.test.yaml -f tests/integration/accounts_compose.yaml --profile replicas up -d --wait --build`
  (from the clean worktree, env from `ops/test-stack.sh env 6`); e2e needs `KC_BASE_URL=http://localhost:$KEYCONNECT_HTTP_PORT`.
- Results: L2 web modules 14 passed (+ P407 1 passed); Playwright all specs 153 passed, 15 skipped (release opt-in
  off), `sharing-settings.spec.ts` 8.32 [dark] failed once under parallel load and passed on rerun (WP-sharing's).
  WP-kpi's `kpi.spec.ts` (9.39-9.45) passes; it needed no server/web change.
## Next
1. 11.40 manual review vs `mockups/web` (screens: system requirements, Outside KeyConnect, chat completions list,
   verify commands, devices list, "You have no group", model insight, Updates line). Note: the GPG fingerprint is
   shown as served (40 hex, no grouping); the mock shows it grouped.
2. Optional cleanup: e2e `web-api.ts` still substitutes index.html for 404 documents, but WP-websec's `app.py` now
   has the SPA fallback (`WebClient`); `Me.groups` and `Downloads.sha256sums_url` landed (client already reads both).
## Run 3 notes (historical)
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

## Run 5
No open automatable 11.x task: group 11 is complete except 11.40 (manual-only). Nothing changed in `server/web`.

### Human checklist (manual-only)
- [ ] 11.40 (#F409) web-frontend "Screens not drawn in the mockup": compare with `mockups/web` the system
  requirements, Outside KeyConnect segment, chat completions list, verify commands, devices list, "You have no
  group", model insight and Updates line. Pass: they reuse mockup components and tokens, no new look. Known
  difference to judge: the GPG fingerprint is shown as served (40 hex, ungrouped); the mockup groups it.
