# tests/e2e

L3: Playwright against the running stack (web client, Keycloak theme, desktop view in a browser).

| File | Purpose |
|---|---|
| `fixtures.ts` | `test` with `signedIn` (Keycloak login form `#username/#password/#kc-login`; account console until the BFF exists), `expectAccessible()` (axe wcag2a/aa, 21aa). |
| `global-setup.ts` | Creates realm `kc-e2e` + user ana via admin REST on 127.0.0.1:18081 (idempotent). Exports `REALM`, `USER`. |
| `package.json` | Dev deps @playwright/test, @axe-core/playwright, typescript, @types/node. |
| `playwright.config.ts` | Projects light, dark, contrast (`contrast: more`); baseURL `KC_BASE_URL` or http://localhost:8480. |
| `smoke.spec.ts` | L3 exemplar: system theme per project + axe; signed-in fixture. |
| `theme.spec.ts` | WP-theme L3: login theme per project (system theme, axe, no inline script under strict CSP, theme button, stacking), wrong password / missing field, OTP step, IdP buttons per realm config, password only to `/auth`. Creates realms `kc-theme*` and per-project users itself. |
| `tsconfig.json` | Type-check only (`npx tsc -p tests/e2e`). |
