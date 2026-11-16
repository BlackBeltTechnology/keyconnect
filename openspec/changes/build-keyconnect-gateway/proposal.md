# Proposal

> plan-proposal is driving this change.

## Why

We want to replace 9router. It has the features we need (subscription OAuth, live quota,
account pooling), but it is vibe-coded: unhandled Responses item types and extra system
messages are silently dropped, Claude thinking signatures are discarded and replaced with
hard-coded fake ones (pi cannot continue a thinking + tool conversation), and it cannot be
updated easily when provider protocols change.

KeyConnect keeps it simple: **unmodified, auto-updated LiteLLM does the heavy lifting**. We add
only what LiteLLM lacks, small and fully tested. The overriding goal: **no silent drops, no lost
signatures, every feature proven by tests**.

## What Changes

### LiteLLM provides (configured, not rebuilt)
Provider protocols and adapters (`/chat/completions`, `/v1/messages` native passthrough,
`/v1/responses`), virtual keys (hashed, budgets, RPM/TPM, expiry), users/teams, deployments,
fallbacks, cooldowns, retries, session affinity, ChatGPT/Codex and Copilot OAuth, spend logs,
price map with scheduled reload, Prometheus metrics, Grafana dashboards, admin UI.

### We add (small, tested)
- **Runtime + auto-update.** Official LiteLLM image, never forked; our code only through public
  extension points (thin `keyconnect-plugin`) plus a small `keyconnect-api` service. A
  Renovate → test gate → deploy/rollback pipeline keeps LiteLLM current.
- **Live model catalog.** models.dev is fetched hourly, validated and registered into LiteLLM at
  runtime; accounts are wildcard deployments, so a new model routes and is costed within the hour
  without a LiteLLM release. pi gets one `keyconnect` provider (small pi extension with dynamic
  refresh) listing every model the user can use, always current.
- **Protocol conformance.** Pass-through only: no prompt rewriting, no client impersonation
  (Claude Code quirks belong in the harness). Each model family is reached in its native dialect
  (Claude → `anthropic-messages`, OpenAI/Codex → `openai-responses`, others →
  `openai-completions`) so signatures survive. A conformance suite driven by pi's own clients
  (multi-turn thinking + tools) gates every release.
- **Subscription accounts.** OAuth login for the subscription providers LiteLLM lacks (Claude
  Pro/Max first, then 9router's others), done on the desktop and pushed to the server.
  Rotation-safe refresh, keep-alive refresh so unused tokens do not expire, and a re-auth
  notification when one does.
- **Quota.** Read real window usage (5h / weekly / monthly) from response headers and provider
  usage endpoints. Owners share a percentage of an account publicly or with named users; admins
  set per-user and global limits. Enforced in one LiteLLM pre-call hook.
- **Identity.** Keycloak (default, bundled) for human login; users, groups and admin role come from Keycloak. Everyone sees everything by default; visibility can be scoped per Keycloak group.
- **Usage KPIs.** Per-user KPI API and per-user Grafana (each user sees only their own data and
  the accounts they own or can use).
- **Admin console.** LiteLLM-style admin views for the Keycloak admin role: users and groups,
  visibility scopes, all accounts, sharing and limit policies, model catalog, routing, gateway
  updates, audit log.
- **Web frontend mockup.** Every user and admin view as a clickable mockup with reusable
  components and themes (`mockups/web`, `ui-contract.md`); specs follow the approved mockup.
- **Desktop client.** Sign-in, provider login + push, accounts and sharing, keys, one-click tool
  setup (pi `models.json`, Claude Code, Codex), notifications, embedded dashboards.

### Not included
Client cloaking, Claude Code bypass, prompt rewriting, web scrapers, MITM, tunnels, MCP bridge,
i18n, non-chat modalities, smart/fusion routing, importing local CLI logins. Advanced sharing
(borrowing, preemption, schedules, credits) is deferred until basic sharing is in use.

## Capabilities

### New Capabilities
- `gateway-runtime`: unmodified LiteLLM + thin plugin + `keyconnect-api`, the extension-point boundary, and the auto-update pipeline.
- `protocol-conformance`: pass-through rules, native dialect per model family, no silent drops, signature preservation, and the conformance suite.
- `subscription-accounts`: provider OAuth login, credential push and storage, refresh and keep-alive, re-auth notification.
- `quota`: plan types, window usage from headers and usage endpoints, owner sharing percentage, per-user and global limits, enforcement.
- `identity`: OIDC login for humans, mapping to LiteLLM users and virtual keys, secret handling.
- `usage-kpis`: per-user KPI API, visibility rules, per-user Grafana, admin dashboards.
- `desktop-client`: the local app and its features.

### Modified Capabilities
- (none: greenfield project)

## Discipline Skills

`security-hardening` (OAuth, secrets, untrusted input) · `observability-instrumentation`
(metrics, KPIs) · `doubt-driven-review` (extension-point boundary, token refresh) ·
`systematic-debugging`.

## Impact

- Repository: `server/plugin`, `server/api` (Python, uv), `client` (TypeScript, npm), `ops/`
  (compose, Grafana, Renovate), `tests/conformance`.
- Runtime: LiteLLM official image, Postgres (LiteLLM requires it), Prometheus, Grafana OSS.
- Desktop: `@earendil-works/pi-ai` for OAuth flows.
- Sharing consumer subscriptions may violate provider ToS; sharing is opt-in, private by default.
- `PROJECT.md` (old pi-ai engine plan) gets replaced to match this change.
