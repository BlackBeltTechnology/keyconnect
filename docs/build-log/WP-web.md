# WP-web build log

## Done (ticked)
11.1, 11.2, 11.5, 11.7, 11.8, 11.10, 11.11, 11.12, 11.14, 11.15, 11.19, 11.24, 11.25, 11.30, 11.35, 11.37, 11.38, 11.42; run 2: 11.29, 11.39.

- `server/web`: mockup ported 1:1 (tokens, base, components CSS, components, charts, format, html) with history
  routing, an API client (`src/api/client.js`) over every `/api/web/*` route in `server/api/openapi.json`, and a
  stateful mock API (`src/api/mock.js`) shared by vitest and Playwright. Inline styles became classes
  (`public/styles/app.css`) or CSSOM (`lib/dom.js`); verified under a strict CSP in e2e. Entry bundle `/js/app.js`.
- Tests: vitest 32 (`npm test --prefix server/web`); Playwright `web.spec.ts` + `smoke.spec.ts` 81 passed, 6 skipped
  (E401 needs the BFF) over light/dark/contrast, axe wcag2a/aa/21aa/22aa clean on all 8 pages and states;
  `tests/integration/test_web_stack.py` 2 passed, 1 skipped.

## Not done, in order
1. 11.3 (E401) and 11.36 (F403): both written in `web.spec.ts`, skipped (`isStub`) until WP-websec's BFF answers
   `/api/web/me` with 401 and `/api/web/auth/login` redirects. F403 also needs a session fixture (sign in the context
   before opening the two tabs); add it when the BFF lands, then run and tick.
2. 11.4 (E402): static half passes; `/api/web/me` 401 half skips while 501. Tick when WP-websec lands.
3. 11.6 (E405): `/api` 301 passes; "`/api/web/me` HTTP 200 JSON with a session" needs a session fixture (BFF).
4. 11.17 (E419): commands, fingerprint, links done; "key and SHA256SUMS links return 200" is skipped while
   `/updates/<v>/...` answers 501 (WP-release).
5. L2 tests needing other WPs' routes (write in `tests/integration/test_web_*.py`): 11.9 (devices, WP-websec),
   11.13 (keys, WP-sync), 11.16 (downloads, WP-release), 11.18 (Open in app / X-Forwarded-Host: assert
   `/api/web/access` `base_url` ignores the header; the href is built client-side from it), 11.20/11.21/11.22/
   11.23/11.31/11.34 (KPI, WP-kpi), 11.27 (remember-me, WP-websec/WP-theme), 11.32 (revoke latency, WP-sync),
   11.33 (device revoke, WP-websec/WP-desktop), 11.41 (LiteLLM 500 on revoke, WP-sync; L1/L3 UI half already tested).
6. 11.40 manual review vs `mockups/web` (screens: system requirements, Outside KeyConnect, chat completions list,
   verify commands, devices list, "You have no group", model insight, Updates line).

## Decisions (record for reviewers)
- 11.29 split: axe on login, OTP and wrong-password in 3 themes runs in WP-theme's `theme.spec.ts` (10.4, 11.28,
  11.43); `web.spec.ts` adds axe + no-U+2014 + badge rule on the `keyconnect` realm's login and wrong-password states
  and a static check that the theme templates/messages hold no U+2014 (covers the OTP copy).
- Login-page tests (E436, F408) open the `keyconnect` realm through `kc-web` with a fixed PKCE challenge; the code is
  never redeemed, so they do not need the BFF.
- History-path fallback (`/metrics/cost` → index.html) is not served by keyconnect-api yet (`app.py`, WP-websec):
  `StaticFiles(html=True)` 404s nested paths. e2e substitutes index.html for 404 page documents (`web-api.ts`).
  WP-websec must add the SPA fallback for the 8 paths (and "Page not found" stays client-side).
- e2e `mockApi`: real `/api/web/*` response unless it is 501, then the shared mock. When a route lands, the tests
  using mock-only overrides (E411 `kc.test.example`, E412 families, revoke 502, empty/error KPI) must switch to
  a session fixture + seeded data or keep interception via `page.route` overrides on that path.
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

## State at end of run 2
- No WP-websec/WP-kpi/WP-sync/WP-release route had landed (all `/api/web/*`, KPI and release routes still 501), so
  every remaining 11.x task is blocked on another WP except 11.40 (manual, for a human reviewer). Resume when
  `git log -- server/api/src/keyconnect_api/auth.py server/api/src/keyconnect_api/routes` shows their work.
