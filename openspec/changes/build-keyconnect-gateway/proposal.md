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
  without a LiteLLM release. Tools add KeyConnect as a normal custom provider (base URL +
  key); `/v1/models` lists every model the user can use, always current.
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
- **Identity and groups.** Keycloak (default, bundled) for human login; each user's group and the
  admin role come from Keycloak. Groups are isolated tenants: members see and share only inside
  their own group; admins see all groups.
- **Usage KPIs.** Per-user KPI API and per-user Grafana (each user sees only their own data and
  the accounts they own or can use).
- **Web client.** Everything after sign-in, which is Keycloak's own login page with a KeyConnect
  theme: the desktop app download (every installer, Open in app), six metrics tabs scoped to me or
  my group; admins also see all groups and get the admin console (`mockups/web`). One generic
  installer; the app gets its server and group from the API.
- **Small background desktop app.** Rust (Tauri 2) tray app with system notifications and a popover
  of quick actions in plain words: tokens left, "don't let others go over 60%", ask for tokens,
  "yes, give 10%" / "no thanks", fallback order, connect a subscription; rerunnable setup wizard. No API keys or tool setup in the app. Mockup in `mockups/app`;
  specs follow it exactly. Admins also get a quick Admin screen here.
- **Sharing in plain words.** Per account a limit ("don't let others go over 60%"), optional
  "give away what I won't use" before the reset, rolling gifts on request ("yes, 10% every week"),
  and a per-person fallback order (own → gifts → group's spare tokens). Design D8.
- **Tool integration through the server API.** Tools add KeyConnect as a custom provider (base URL
  + API key from the web client's API access page). KeyConnect never writes tool config files.

### Not included
Client cloaking, Claude Code bypass, prompt rewriting, web scrapers, MITM, tunnels, MCP bridge,
i18n, non-chat modalities, smart/fusion routing, importing local CLI logins. Advanced sharing
(borrowing, preemption, schedules, credits) is deferred until basic sharing is in use.

## Capabilities

### New Capabilities
- `gateway-runtime`: unmodified LiteLLM + thin plugin + `keyconnect-api`, the extension-point boundary, and the auto-update pipeline.
- `protocol-conformance`: pass-through rules, native dialect per model family, no silent drops, signature preservation, and the conformance suite.
- `subscription-accounts`: provider OAuth login, credential push and storage, refresh and keep-alive, re-auth notification.
- `quota`: plan types, window usage from headers and usage endpoints, per-account limit (ceiling) and leftover rule, fair split, admin bounds, enforcement.
- `share-requests`: ask someone for tokens, rolling gifts (yes / no thanks / stop), limit per account, leftovers before reset, fallback order, ask expiry, notifications.
- `identity`: OIDC login for humans, mapping to LiteLLM users and virtual keys, secret handling.
- `usage-kpis`: per-user KPI API scoped to the caller's group, per-user metrics, admin dashboards across groups.
- `desktop-client`: the small native app (sign in, accounts, share requests and grants, endpoint and key, quick admin screen).
- `web-frontend`: web client after Keycloak sign-in: desktop app download page, six metrics tabs scoped to me / my group (admins: all groups), admin console; plus the Keycloak login theme.
- `web-security`: Keycloak OIDC + PKCE, BFF session cookies, MFA/step-up, one-time app hand-off, per-request authorization, browser hardening, rate limits, audit.

### Modified Capabilities
- (none: greenfield project)

## Discipline Skills

`security-hardening` (OAuth, secrets, untrusted input) · `observability-instrumentation`
(metrics, KPIs) · `doubt-driven-review` (extension-point boundary, token refresh) ·
`systematic-debugging`.

## Impact

- Repository: `server/plugin`, `server/api` (Python, uv), `server/web` (web frontend), `client`
  (Rust, Tauri 2), `ops/` (compose, Caddy, Keycloak theme, Grafana, Renovate), `tests/conformance`.
- Runtime: one Docker Compose stack: Caddy, LiteLLM (official image + plugin), keyconnect-api,
  Keycloak (+ theme), Postgres, Redis, Prometheus, Grafana OSS.
- Release: CI builds signed multi-arch images and signed installers per version; the installers ship
  as a `keyconnect-installers` image served by the server (design D16).
- Desktop: Rust thin client; provider OAuth and token handling run in `keyconnect-api` (design D15).
- Sharing consumer subscriptions may violate provider ToS; sharing is opt-in, private by default.
- `PROJECT.md` (old pi-ai engine plan) gets replaced to match this change.
