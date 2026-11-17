# Tasks

Each group lands its own tests and docs. "Verify" names the check that closes the task.
Specs: `specs/<capability>/spec.md`. Design: `design.md` (D1–D17).

## 1. Repository and dev stack

- [ ] 1.1 Replace `PROJECT.md` with a short pointer to this change and create the layout `server/plugin`, `server/api` (Python, uv), `server/web`, `client` (Tauri 2), `ops/`, `tests/conformance`; verify `ls` shows each with an `AGENTS.md`.
- [ ] 1.2 Add `ops/compose.yaml` dev profile: Caddy, LiteLLM (official image by digest), Postgres (litellm, keyconnect, keycloak databases), Redis, Keycloak, Prometheus, Grafana; verify `docker compose up -d` reaches healthy on every service.
- [ ] 1.3 Add CI skeleton (lint, type check, unit tests for Python, Rust and web; compose smoke test); verify a pull request runs every job green.
- [ ] 1.4 Configure the domain through `.env` (`KEYCONNECT_DOMAIN`, default `keyconnect.example.com`) with no hard-coded host anywhere; verify `rg keyconnect.example.com server client ops` matches only defaults and docs.

## 2. Gateway runtime (gateway-runtime, D1)

- [ ] 2.1 Build the `keyconnect-plugin` wheel and `FROM <litellm digest>` image that adds only the wheel and config; verify an image diff test shows no changed LiteLLM files.
- [ ] 2.2 Implement the pre-call hook (group isolation, account limit, gifts, queue) as a stub that allows and logs; verify a proxy test sees the hook run once per request on `/v1/responses`, `/v1/chat/completions` and `/v1/messages`.
- [ ] 2.3 Implement the success hook (usage attribution owner / gift / pool, quota from `llm_provider-*` headers) and failure hook (429 → cooldown until provider reset, auth error → needs sign-in); verify unit tests with recorded headers.
- [ ] 2.4 Install the headroom routing strategy at startup on top of LiteLLM deployment affinity; verify a conversation stays on one account and a new one goes to the account with most room.
- [ ] 2.5 Scaffold `keyconnect-api` (FastAPI, OpenAPI published, health endpoint, migrations job); verify `/healthz` and the generated OpenAPI file in CI.
- [ ] 2.6 Document the extension-point boundary in `docs/architecture.md`; verify every hook and API used is listed in `docs/research/litellm-extension-points.md`.

## 3. Identity and LiteLLM sync (identity, litellm-admin, D11, D17)

- [ ] 3.1 Keycloak realm export: `keyconnect` realm, one group per user, `keyconnect-admin` role, clients for web (confidential, PKCE), desktop (public, PKCE) and LiteLLM admin site (admin role only); verify a realm import test.
- [ ] 3.2 Sharing rules as Keycloak group attributes with realm defaults (highest limit 80%, default limit 60% with sharing off, biggest gift 50%, safety margin, ask expiry, per-provider lower limits); verify `keyconnect-api` reads effective rules per group in a unit test.
- [ ] 3.3 Sync Keycloak groups and users into LiteLLM teams and internal users, and KeyConnect API keys into LiteLLM virtual keys; verify an integration test creates, renames and removes each.
- [ ] 3.4 Reconcile every 5 minutes and after each change: put back conflicting edits made in the LiteLLM admin site and log them; verify a test edits a key budget in LiteLLM and sees it restored and logged.
- [ ] 3.5 Configure LiteLLM admin site SSO with Keycloak (admin role only, within 5 free users), our logo and favicon; verify a member is refused and an admin lands on the site.
- [ ] 3.6 Audit log: structured `keyconnect-api` log (who, what, before, after) kept 1 year, plus Keycloak admin events; verify each sharing change and key action writes one entry.

## 4. Model catalog (gateway-runtime, D3)

- [ ] 4.1 Hourly models.dev fetch with validation (schema, no mass disappearance) and last-good copy; verify tests with a broken and a shrunken fixture.
- [ ] 4.2 Convert to LiteLLM's model map (per-token prices, limits, capability flags, provider ids), overlay on the image's bundled map, never delete LiteLLM-only fields; verify golden conversion tests.
- [ ] 4.3 Serve the map at `LITELLM_MODEL_COST_MAP_URL` and trigger `/reload/model_cost_map`; verify every worker reports the new model in a multi-worker test.
- [ ] 4.4 OpenRouter gap-filler and per-account availability (provider model list hourly, jittered, ETag); verify an unknown model routes with price marked estimate.
- [ ] 4.5 Per-user `/v1/models` with context window, max output, prices, reasoning and input types; verify it lists only models the caller's group can use.

## 5. Protocol conformance (protocol-conformance, D2, D5)

- [ ] 5.1 Dialect inventory: every request and response item type for Responses, Chat Completions and Messages is converted, passed through, downgraded as documented, or rejected with 400; verify the schema-coverage meta-test fails on an unhandled type.
- [ ] 5.2 Golden fixtures recorded from real clients (pi, Codex, Claude Code, OpenAI SDK); verify replay tests pass.
- [ ] 5.3 Multi-turn thinking + tool tests driven by pi's `openai-responses` client for each model family (Claude, GPT/Codex, Gemini, GLM, Kimi, DeepSeek), checking Claude signatures survive; verify the suite runs in CI against the pinned LiteLLM.
- [ ] 5.4 Claude Code over `/v1/messages` multi-turn thinking + tools; verify signatures round-trip.
- [ ] 5.5 Drift test (exposed metadata equals LiteLLM's registered metadata) and nightly direct-vs-proxy parity; verify nightly job reports.
- [ ] 5.6 Verify open items: empty-200 check, wildcard deployments with the served map, pi dynamic model refresh; record results in `docs/research/`.

## 6. Subscription accounts (subscription-accounts, D6, D15)

- [ ] 6.1 Provider definitions as versioned data with one contract test each; verify the Claude definition test.
- [ ] 6.2 Server-run OAuth: start login, authorize URL, loopback or device code, code exchange, encrypted token storage; verify an end-to-end test with a fake provider.
- [ ] 6.3 Write the account as a LiteLLM wildcard deployment with `kc_*` model_info fields and the fresh token; verify the deployment appears with those fields.
- [ ] 6.4 Single-flight rotation-safe refresh and adaptive keep-alive refresh (about 80% of lifetime, jittered); verify concurrency and expiry tests.
- [ ] 6.5 Notification ladder: refresh failing, expiring soon, needs sign-in; verify events reach the desktop notification API.
- [ ] 6.6 Claude Pro/Max provider; verify live sign-in and a multi-turn request through the conformance suite.
- [ ] 6.7 Google AI Pro (Gemini) provider; verify the same.
- [ ] 6.8 Kimi Coding provider; verify the same.
- [ ] 6.9 Remaining 9router subscription providers, one task each when started; verify the same.

## 7. Quota (quota, D7)

- [ ] 7.1 Plan types and quota snapshots `{window, usedPct, resetAt, source}` from headers; verify parser tests per provider.
- [ ] 7.2 Active usage fetchers ported from 9router per provider; verify recorded-response tests.
- [ ] 7.3 Enforce the owner's limit (with taper), leftovers rule, fair split of pool headroom in the pre-call hook; verify scenario tests from `specs/quota/spec.md`.
- [ ] 7.4 Cooldown until provider reset on 429, reset times honoured without a cap; verify test.

## 8. Sharing (share-requests, D8)

- [ ] 8.1 Asks, answers (yes with %, duration; no thanks), ask expiry; verify API tests within one group and refusal across groups.
- [ ] 8.2 Rolling gifts renewed at each reset, stop, unused part released before reset; verify simulation tests matching `mockups/sharing/`.
- [ ] 8.3 Per-person queue: own accounts, gifts in approval order, group spare last; reorder; ended gifts leave by themselves; verify routing tests.
- [ ] 8.4 Notifications: ask, answer with place in queue, gift nearly used, gift ended; verify event tests.

## 9. Usage KPIs (usage-kpis, D9, D10)

- [ ] 9.1 KPI API (requests, tokens, cost, latency, errors, per account, per person) scoped to me / my group / all groups for admins; verify cross-group access returns 403.
- [ ] 9.2 Grafana per user via Keycloak with the KPI API as its only data source; Prometheus only on admin dashboards; verify a member query is filtered to their group.
- [ ] 9.3 Artificial Analysis daily fetch, cache, id mapping with unmatched flagged; verify mapping tests and attribution shown.

## 10. Web security (web-security, D14)

- [ ] 10.1 BFF: Authorization Code + PKCE, `__Host-` session cookie, idle and absolute timeouts, back-channel logout; verify tests and no tokens in browser storage.
- [ ] 10.2 Per-request authorization from the token (group, admin role) on every route and metrics query; verify a route-coverage test.
- [ ] 10.3 Headers (CSP, HSTS, nosniff, no-referrer), CSRF, CORS, rate limits; verify a header test and a ZAP baseline scan in CI.
- [ ] 10.4 Desktop hand-off: single-use 60-second code bound to the user; verify replay and expiry tests.
- [ ] 10.5 Keycloak login theme from `mockups/web/#/keycloak` (login, errors, OTP, reset, identity providers, WebAuthn); verify screenshots match the mockup in three themes.

## 11. Web client (web-frontend, D12, D13)

- [ ] 11.1 Port tokens, themes (system default, more contrast → high contrast, user override per device) and components from `mockups/web`; verify visual tests against mockup screenshots.
- [ ] 11.2 API access page (base URL, keys create/revoke, copy-only snippets: pi `openai-responses`, Codex, Claude Code, SDK); verify a key is shown once and snippets match the mockup.
- [ ] 11.3 Desktop app page (OS switch, installers via signed URLs, Open in app); verify download links expire.
- [ ] 11.4 Six metrics tabs with scope Me / My group / All groups (admins), time range, open full metrics; verify each tab against the KPI API.
- [ ] 11.5 No admin pages or admin links; verify a route test finds none, and axe reports no WCAG 2.2 AA violations on every page in three themes.

## 12. Desktop app (desktop-client, D12, D15)

- [ ] 12.1 Tauri 2 shell: tray icon, popover, tray menu, open at login, bundled mockup view with strict CSP; verify on macOS, Windows and Linux in CI.
- [ ] 12.2 Generated Rust client from the OpenAPI file; verify CI fails on a breaking server change.
- [ ] 12.3 Setup wizard (server, Keycloak sign-in via system browser with loopback, notifications, open at login), rerunnable; verify end-to-end test.
- [ ] 12.4 Accounts: tokens left, limit slider within group rules, give away leftovers, gifts, queue, connect a subscription, sign in again; verify UI tests against `mockups/app`.
- [ ] 12.5 Asks: yes with %, no thanks, stop, ask someone; OS notifications with actions; verify notification tests.
- [ ] 12.6 Refresh token in OS keychain, `keyconnect://` deep link with one-time code, themes; verify tests per OS.

## 13. Release and deployment (release-deployment, D16)

- [ ] 13.1 Production compose: Caddy routes `/v1`, `/api`, `/`, `/auth`, `/metrics`; LiteLLM admin site on `gateway.<domain>`; migrate job; health checks; verify a staging deploy.
- [ ] 13.2 CI release on tag: multi-arch images, installers (macOS notarized, Windows x64/ARM64, Linux), `SHA256SUMS`, signed update manifest, `keyconnect-installers` image; verify a tag build.
- [ ] 13.3 Renovate for the LiteLLM digest: pull request, conformance suite as the gate, rollback by revert; verify a test bump.
- [ ] 13.4 Installer serving, app self-update from its own server, minimum app version; verify an old app is told to update.
- [ ] 13.5 Nightly Postgres dumps and restore drill; verify a restore into a fresh stack.
- [ ] 13.6 Operator guide in `README.md` and `docs/deploy.md`; verify a clean install following it.

## 14. Integration

- [ ] 14.1 End-to-end: sign in, connect Claude, create a key, run pi multi-turn thinking + tools, ask and get a gift, see metrics; verify in staging.
- [ ] 14.2 Pre-release security review (`security-hardening`) of OAuth, secrets and untrusted input; verify findings closed.

## Workflow follow-up

- Archive the change after release review.
- Code-signing identities (Apple Developer ID, Windows signing) are needed before 13.2 ships signed installers.
