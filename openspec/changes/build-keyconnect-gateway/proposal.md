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
`/v1/responses`), virtual keys (hashed, RPM and parallel limits, expiry), teams, deployments, the
router (with KeyConnect's strategy), price map with reload, spend logs, admin UI (used as the
LiteLLM admin site). Its own affinity, cooldowns, fallbacks and file-based subscription logins are
not used for KeyConnect accounts (D1).

### We add (small, tested)
- **Runtime + auto-update.** Official LiteLLM image, never forked; our code through public
  extension points (thin `keyconnect-plugin`) plus one documented internal touchpoint (installing
  the routing strategy, tested on every bump, fail closed) and a small `keyconnect-api` service. A
  Renovate pull request → conformance gate → release → operator upgrade pipeline keeps LiteLLM
  current (design D1, D16).
- **Live model catalog.** models.dev is fetched hourly, validated and registered into LiteLLM at
  runtime; accounts are wildcard deployments, so a new model routes and is costed within the hour
  without a LiteLLM release. `/v1/models` lists every model the user can use (D3).
- **Protocol conformance.** Pass-through only: no prompt rewriting, no client impersonation
  (Claude Code quirks belong in the harness). Users register KeyConnect as `openai-responses`
  for every model: LiteLLM's Responses bridge carries Claude's signed thinking through
  `encrypted_content`, so signatures survive. A conformance suite driven by pi's own clients
  (multi-turn thinking + tools) gates every release (D2, D5).
- **Subscription accounts.** OAuth login for every subscription provider, run by `keyconnect-api`
  (Claude Pro/Max, then Google AI Pro, Kimi Coding, then 9router's others, including ChatGPT and
  Copilot). The server runs the flow and stores the tokens; the
  desktop app only opens the browser and catches the redirect. Rotation-safe refresh, keep-alive
  refresh so unused tokens do not expire, and a re-auth notification when one does (D6, D15).
- **Quota.** Real window usage (5h / weekly / monthly) from response headers and provider usage
  endpoints, enforced by the KeyConnect routing strategy with in-flight reservations (D1, D7).
- **Sharing in plain words.** Per account a limit ("don't let others go over 60%"), optional
  "give away what I won't use" before the reset, asks answered with rolling gifts ("yes, 10%
  every week"), and a per-person queue: own accounts, then gifts in approval order (a new gift
  joins the end, an ended gift leaves, the user can reorder), then the group's spare tokens.
  Sticky routing per conversation. Admins set bounds, not slices (D8). Interactive explainer:
  `mockups/sharing/`.
- **Identity and groups.** Keycloak (default, bundled) for human login; each user's group and the
  admin role come from Keycloak. Groups are isolated tenants: members see and share only inside
  their own group; admins see all groups (D11).
- **Usage KPIs.** Per-user KPI API (scopes me, group, and all for admins) behind the web client's
  six metrics tabs; no Grafana, no Prometheus (D10).
- **Web client.** Everything after sign-in, which is Keycloak's own login page with a KeyConnect
  theme (`mockups/web/#/keycloak`): API access (base URL, keys, copy-only tool snippets),
  desktop app download (every installer, Open in app), six metrics tabs scoped to me or my group;
  admins also see all groups (D12, D14). No admin pages (D17).
- **LiteLLM admin site.** LiteLLM's own admin site on its own subdomain is the only admin interface;
  KeyConnect has no admin pages (accounts are LiteLLM deployments, sharing rules are Keycloak group
  attributes, updates are pull requests). Not linked from KeyConnect; admins open its own URL.
  Keycloak SSO for the admin role only (within LiteLLM's 5 free seats). One owner per thing:
  Keycloak owns people, groups and sharing rules; KeyConnect owns keys, limits, accounts and models
  in LiteLLM and puts back edits made there; aliases, fallbacks, guardrails, MCP servers and cache
  belong to the LiteLLM admin site (D17).
- **Small background desktop app.** Rust (Tauri 2) tray app with system notifications and a
  popover of quick actions in plain words: tokens left, the limit slider, ask for tokens, "Yes,
  give 10%" / "No thanks", the queue, connect a subscription; rerunnable setup wizard. No API keys
  or tool setup in the app; tools use the server API (D4, D12, D15). Mockup: `mockups/app`.
- **Tool integration through the server API.** Tools add KeyConnect as a custom provider. KeyConnect
  never finds, writes or updates tool config files (D4).
- **Themes.** Web client, Keycloak theme and desktop app follow the system light/dark setting by
  default (system "more contrast" → high contrast); users can pick light, dark or high contrast.
- **Deployment and release.** One Docker Compose stack on the remote server (Caddy, LiteLLM +
  plugin, keyconnect-api, Keycloak + theme + event listener, Postgres, Redis, a separate Redis for
  the KeyConnect ledger, backup). CI builds
  signed multi-arch images and signed installers for every version; the installers ship as an
  image the server serves to signed-in users, and installed apps update from their own server
  (D16).

### Mockups
All three are approved and are the source of truth for the specs (D13): `mockups/web/` (web client,
Keycloak theme), `mockups/app/` (desktop app), `mockups/sharing/` (sharing explainer).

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
- `identity`: Keycloak login for humans, one group per user, synced membership, admins as the only LiteLLM users, member keys as LiteLLM team keys, secret handling.
- `usage-kpis`: per-user KPI API with scopes me / group / all (admins), data from KeyConnect's `request_events` table, Artificial Analysis model insight.
- `desktop-client`: background tray app (setup wizard, accounts, limit slider, asks and gifts, queue, notifications, no admin screen); no keys or tool setup.
- `web-frontend`: web client after Keycloak sign-in: API access page, desktop app download page, six metrics tabs scoped to me / my group (admins: all groups; no admin pages or admin links); plus the Keycloak login theme.
- `web-security`: Keycloak OIDC + PKCE, BFF session cookies, MFA for admin hosts, route classes, admin gate, per-request authorization, browser hardening, rate limits, audit.
- `release-deployment`: Docker Compose stack, CI-built signed images and installers per version, installer serving and app self-update, health checks and backups.
- `litellm-admin`: LiteLLM admin site as the only admin interface, on its own subdomain, admin-only SSO, unlinked from KeyConnect; ownership split and reconciliation with KeyConnect; accounts as deployments with KeyConnect metadata; sharing rules as Keycloak group attributes.

### Modified Capabilities
- (none: greenfield project)

## Discipline Skills

`security-hardening` (OAuth, secrets, untrusted input) · `observability-instrumentation`
(metrics, KPIs) · `doubt-driven-review` (extension-point boundary, token refresh) ·
`systematic-debugging`.

## Impact

- Repository: `server/plugin`, `server/api` (Python, uv), `server/web` (web frontend), `client`
  (Rust, Tauri 2), `ops/` (compose, Caddy, Keycloak theme, Renovate), `tests/conformance`.
- Runtime: one Docker Compose stack: Caddy, LiteLLM (official image + plugin), keyconnect-api,
  Keycloak (+ theme, event listener), Postgres, Redis, `redis-kc`, `backup`.
- Release: CI builds signed multi-arch images and signed installers per version; the installers ship
  as a `keyconnect-installers` image served by the server (design D16).
- Desktop: Rust thin client; provider OAuth and token handling run in `keyconnect-api` (design D15).
- Sharing consumer subscriptions may violate provider ToS; sharing is opt-in, private by default.
- `PROJECT.md` (old pi-ai engine plan) gets replaced to match this change.
