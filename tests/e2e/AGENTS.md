# tests/e2e

L3: Playwright against the running stack (web client, Keycloak theme, desktop view in a browser).

| File | Purpose |
|---|---|
| `fixtures.ts` | `test` with `signedIn` (real web session: `/metrics` -> `/api/web/auth/login` -> Keycloak form `#username/#password/#kc-login` -> back on `/metrics`), `signInAs(page, user?, path?)`, `resetSigninLimit()` (clears web-security's per-IP sign-in limit in redis-kc on `KC_PORT_REDIS_KC`; the `context` fixture runs it before every `/api/web/auth/login`), `expectAccessible()` (waits for finite animations, then axe wcag2a/aa/21aa/22aa). |
| `global-setup.ts` | Seeds user ana in group `platform` of the `keyconnect` realm via admin REST on `KC_KEYCLOAK_ADMIN_URL` (idempotent). Exports `REALM`, `GROUP`, `USER`. |
| `package.json` | Dev deps @playwright/test, @axe-core/playwright, typescript, @types/node. |
| `playwright.config.ts` | Projects light, dark, contrast (`contrast: more`); baseURL `KC_BASE_URL` or http://localhost:8480. |
| `smoke.spec.ts` | L3 exemplar: system theme per project + axe (web client through `mockApi`); signed-in fixture. |
| `web-api.ts` | `mockApi(page, overrides)`: every non-sign-in `/api/web/*` call answered by the shared mock `server/web/src/api/mock.js` (UI on fixed data, no session needed); 404 page-path documents get the web client's index.html; strict CSP on documents. `PAGES`. |
| `web.spec.ts` | Web client L3 (11.x): signed out (E401 and F403 two-tab sign-out on the real BFF session; F408 login page reduced motion; E436 login and wrong-password axe + copy, theme templates free of U+2014), axe + copy rules on 8 pages, request log (E404), sidebar (E406), devices (E407), open asks (E410), API access (E411-E413, revoke, X401), states (E430, X403), history (F402), race (F405), themes (F406), download page per user agent (E417, E4012, E419, E421). |
| `theme.spec.ts` | WP-theme L3: login theme per project (system theme, axe, no inline script under strict CSP, theme button, stacking), wrong password / missing field, OTP step, IdP buttons per realm config, password only to `/auth`. Creates realms `kc-theme*` and per-project users itself.; 10.23 password canary starts at `/api/web/auth/login` (keyconnect realm). |
| `tsconfig.json` | Type-check only (`npx tsc -p tests/e2e`). |
