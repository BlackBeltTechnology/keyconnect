# Design

> Living draft. Decisions are recorded as they are made in the planning discussion; open
> questions are listed at the end and resolved before `tasks.md` is written.

## Context

9router (`docs/research/9router.md`) has the subscription features we need but silently drops
message types (`open-sse/translator/request/openai-responses.js`), discards Claude thinking
signatures and substitutes hard-coded fake ones (`open-sse/translator/response/claude-to-openai.js`,
`open-sse/config/defaultThinkingSignature.js`), and keeps ~130 hand-written translators that
must be fixed by hand on every provider change. LiteLLM (`docs/research/litellm.md`,
`docs/research/litellm-subscriptions.md`) has the provider protocols, routing primitives and
metrics, but lacks Claude subscription OAuth, subscription quota windows and quota sharing.

## Goals / Non-Goals

**Goals:** no silent drops, no lost signatures, new models usable within the hour without a
LiteLLM release, LiteLLM never forked, every feature covered by tests.

**Non-Goals:** rewriting provider protocols, impersonating clients, prompt rewriting, the
rejected 9router features listed in `proposal.md`.

## Decisions

### D1. LiteLLM unmodified, reached only through public extension points
Official LiteLLM image by digest, no fork, no source patch, no `litellm-enterprise`. Our image is
`FROM` it plus the `keyconnect-plugin` wheel and config; everything else lives in
`keyconnect-api`. LiteLLM code updates ship only as CI-tested images applied by the admin.
Verified against the v1.109.1 source (`docs/research/litellm-extension-points.md`):
- **Hooks** (`CustomLogger`, loaded from `litellm_settings.callbacks`): `async_pre_call_hook`
  enforces group isolation, the account's limit, gifts and the queue; `async_log_success_event`
  attributes usage (owner, gift, pool) and reads quota from the `llm_provider-*` response headers;
  `async_post_call_failure_hook` turns 429s into cooldowns until the provider's reset and auth
  failures into "sign in again".
- **Routing:** LiteLLM's built-in deployment affinity (session id, user key, Responses
  `previous_response_id`) gives sticky routing. Choosing among accounts by headroom is a
  `CustomRoutingStrategyBase`, which the proxy config can't name, so the plugin installs it with
  `router.set_custom_routing_strategy` at startup.
- **Accounts are deployments** created and updated by `keyconnect-api` through `/model/new`,
  `/model/update` and `/model/delete` (stored in LiteLLM's database, no restart), one wildcard
  deployment per account.
- **Claude subscriptions need no custom provider:** LiteLLM already accepts Anthropic OAuth
  tokens (`sk-ant-oat…`) and sets the OAuth beta header. `keyconnect-api` signs in and refreshes,
  then writes the fresh token into the deployment. `CustomLLM` is kept for providers LiteLLM lacks.
- **Not used:** LiteLLM's `claude_code` harness (runs the Claude Code CLI, i.e. client
  impersonation) and file-based token stores such as the ChatGPT authenticator's local auth file
  (they refresh on their own, which races with our single-flight refresh); tokens come from
  `keyconnect-api` instead.
- **Keys and groups:** LiteLLM virtual keys (one per KeyConnect API key) and one team per group,
  created by `keyconnect-api`; both free. Not `custom_auth`, so spend logs and the LiteLLM admin site
  keep working.

### D2. Pass-through messaging; users register `openai-responses`
The proxy never rewrites prompts or imitates a client. Users register KeyConnect as
**`openai-responses`** at `https://<server>/v1`, for every model. Reason, verified in LiteLLM
v1.109.1 source and pi-ai: LiteLLM's Responses bridge encodes Claude's signed `thinking_blocks`
into the reasoning item's `encrypted_content` and decodes them back in the original order on the
next turn (`litellm/responses/litellm_completion_transformation/reasoning_items.py`,
`transformation.py`); pi's `openai-responses` client sends `store: false` with
`include: ["reasoning.encrypted_content"]` and replays those items. So Claude's signatures survive,
OpenAI models are native, and the bridge carries reasoning for the others (it merges reasoning
onto the answering message, as DeepSeek and Kimi expect). By contrast `openai-completions` loses
Claude's signatures (pi ignores `thinking_blocks`), and registering everything as
`anthropic-messages` would translate every non-Claude model.
Exceptions: tools that speak only Anthropic (Claude Code) use `/v1/messages`, which is native for
Claude; tools that speak only chat completions still work but Claude forgets its thinking between
turns. The conformance suite (D5) runs multi-turn thinking + tools for every model family over
`openai-responses` on the pinned LiteLLM version, so a regression blocks the update.

### D3. Model catalog: models.dev hourly, registered into LiteLLM at runtime
- **Source:** `https://models.dev/api.json` (keyless; limits, prices, reasoning and effort levels,
  tools, modalities, release dates; verified 324 providers incl. Anthropic, OpenAI, Google,
  Copilot, Moonshot, Z.ai). Fallback: OpenRouter `/api/v1/models` (its prices are OpenRouter's,
  used only as a gap-filler). Baseline: the map bundled with the installed LiteLLM.
- **Availability per account:** each account's own token asks the provider's model list which
  models it may use (hourly, jittered, ETag where supported).
- **Pipeline:** `keyconnect-api` fetches hourly → validates (valid JSON, expected schema, no mass
  disappearance) → keeps last good copy on failure → converts to LiteLLM's schema (per-million →
  per-token prices, limits, capability flags, provider id mapping) → serves it as LiteLLM's model
  map (`LITELLM_MODEL_COST_MAP_URL`) and triggers `/reload/model_cost_map`, so every worker
  reloads it (no per-worker `register_model`). The served map starts from the map bundled in the pinned image (LiteLLM's
  backup, never GitHub `main`) and overlays models.dev. Merge rule: add new models, update fields models.dev knows, never delete
  LiteLLM-only details (long-context tiers, 1h cache price).
- **Routing at runtime:** each account is a wildcard deployment (`anthropic/*`, `openai/*`, …), so a
  new model id routes immediately; once registered, LiteLLM uses its metadata for the
  context-window check, max-token defaults and cost. Our quota hook reads the same catalog.
- **Unknown model** (routable, not yet in any source): works; context/price shown as unknown;
  USD caps use the provider sibling price, marked as estimate.
- No GitHub downloads, no LiteLLM setup at runtime.

### D4. Tools connect like any other provider
KeyConnect is one endpoint (`https://<server>/v1`) used with the user's own API key. Every tool adds
it the normal way as a custom provider: `openai-responses` where the tool supports it (pi, Codex,
OpenAI SDK), Anthropic base URL for Claude Code, chat completions only as a fallback (D2).
KeyConnect never finds, writes or updates tool config files (where each tool keeps its config
changes between versions, and silent edits are risky). The web client's **API access** page shows
the base URL, the user's API keys and copy-only snippets per tool. The server exposes the per-user
model list (`/v1/models`, with context window, max output, prices, reasoning and input types) so
tools that read it stay current. Optional later: a small pi extension that refreshes pi's model
list live from that endpoint; not required.

### D5. Conformance suite gates every release
Exhaustive dialect types (nothing dropped silently: convert, passthrough, documented downgrade
or explicit 400), schema-coverage meta-test, golden fixtures recorded from real clients,
multi-turn thinking + tool tests driven by pi's own clients through the proxy, catalog
conversion tests, drift test (exposed metadata = LiteLLM's registered metadata), nightly
direct-vs-proxy parity.

### D6. Subscription accounts
OAuth login for every subscription provider 9router supports (order: Claude Pro/Max, Google AI
Pro (Gemini), Kimi Coding, then the rest), run by `keyconnect-api` (the desktop app only opens
the browser and catches the redirect, D15), tokens encrypted at rest. Provider definitions (endpoints, client
ids, headers, quota endpoint) are versioned data with a contract test each. Rotation-safe
single-flight refresh (re-read before refresh, adopt newer token). Adaptive keep-alive refresh
per token (e.g. at ~80% of lifetime plus a per-provider minimum interval, jittered) so unused
refresh tokens do not expire. Notification ladder: refresh failing → expiring soon → needs
re-auth (OS notification + one-click re-login).

### D7. Quota observation
Plan types: `metered`, `prepaid`, `subscription_window`, `subscription_requests`, `rate_limited`,
`unlimited`. Snapshots `{window, usedPct, resetAt, source}` from response headers (passive) and
provider usage endpoints ported from 9router's fetchers (active). Provider-reported reset times
are honoured without a cap.

### D8. Sharing in plain words: a limit, gifts, leftovers, a fallback order
Explainer with simulations: `mockups/sharing/`. The UI says "tokens"; underneath, subscription
accounts count percent of each provider window, pay-per-token accounts count dollars or tokens per
period.
- **"Don't let others go over 60%."** Per account the owner sets one limit (the ceiling). Others may
  use the account while the window's total usage is below it (with an optional taper that slows
  them from e.g. 40%). The owner is never gated and always keeps 100 − limit. The gate reads total
  usage, the one number providers always report.
- **"Give away what I won't use."** Optional per account: near the reset, whatever the owner can't
  use even at their maximum pace (× time left × safety margin) opens to the group, so paid tokens
  aren't lost. Others may use `max(limit headroom, leftovers)`.
- **"Can I get some tokens?" "Yes, 10% every week."** Asks stay. A gift is a rolling percentage of
  every window (renews at each reset), for a day, a week or until stopped. It lives inside the
  owner's limit, is reserved against the group pool, still yields to the owner, and whatever the
  person can't use before the reset is released to everyone.
- **"When mine run out, use the next one." The queue.** Each person has one ordered queue: their own
  accounts, then gifts in the order they were approved. When someone says yes, the gift is appended
  to the end; when a gift ends (its duration runs out or the owner stops it) it is removed by
  itself. The person can move any item up or down. The group's spare tokens are always last.
  KeyConnect uses the first item with room (inside the group's spare tokens, the account with the
  most room); usage on an account counts against the gift first,
  then the group pool. A "said yes" notification tells the person the gift's place in the queue.
- **Fair use of the pool:** each active person gets at most an equal split of the live headroom.
- **Routing:** sticky per conversation (prompt cache); a new conversation goes to the source with
  the most room after the conversations already pinned there; it moves only when that source's
  gate closes, it returns 429 or fails, and that source cools down until its reset.
- **Admin bounds, not slices:** highest limit owners may set (default 80%), default limit for new
  accounts (60%, sharing off until the owner turns it on), biggest gift (50%), safety margin, ask
  expiry, lower limits per provider. No cross-group sharing (D11).

### D9. Model insight (Artificial Analysis)
`keyconnect-api` fetches `GET /api/v2/language/models` once a day with one shared free key
(100 requests/24 h; intelligence index, median speed/TTFT, prices), caches it, maps AA ids to our
model ids (unmatched flagged, never guessed). The client shows it beside the user's own KPIs and
remaining quota for the models they can use, with the required attribution. Display only.

### D10. Usage KPIs and Grafana
Per-user KPI API with server-enforced visibility (D11). Real Grafana per user via the same
Keycloak login, with our KPI API as its only data source (forwarded identity);
Prometheus/Postgres only in admin dashboards.

### D11. Identity and groups as isolated tenants (Keycloak)
Keycloak is the default identity provider and ships in the compose stack; it can federate
GitHub/Google or a company directory. Users, their group and the admin role come from the
Keycloak token; KeyConnect stores no membership of its own.

A group is a tenant. Each user belongs to exactly one group (confirmed). Inside a group
everyone sees everyone: members, accounts, sharing and usage. Members can ask anyone in their
group for a share and grant shares only to people in their group. Nothing crosses groups: users
never see other groups' people, accounts or usage, and routing only uses accounts of the
caller's group. The server enforces this on every API, the KPI API and metrics. Admins (Keycloak
admin role) see all groups in the web client's metrics; sharing rules are Keycloak group
attributes with realm defaults (D17). There are
no visibility settings and no group-to-group grants. Metrics use the same Keycloak realm with
the group as the tenant boundary.

### D12. Two clients with separate jobs
- **Desktop app (everyone): background notifier with quick actions.** Lives in the menu bar / system
  tray (no dock window), opens at login. Clicking the tray icon opens a small popover: Accounts
  (tokens left, "Don't let others go over" slider, "Give away what I won't use", gifts you
  give, your fallback order, connect a subscription, sign in again) and Asks ("Yes, give 10%",
  "No thanks", stop a gift, ask someone for tokens). All copy in plain words (D8).
  Right-clicking gives a tray menu with the same quick actions.
  System notifications for asks (with "Yes, give 10%" / Open), answers, expiring logins and a
  nearly used share. A setup wizard on first run (server, Keycloak sign-in in the browser,
  notifications, open at login) can be run again from Settings. The app has no API keys and no
  tool setup: tools talk to the server API directly (D4). No admin screen (D17).
  Mockup: `mockups/app/`.
- **Web client: everything after sign-in.** Sign-in is Keycloak's (D14); the web client itself has
  no sign-in form and no public page. After Keycloak login, `/` opens the metrics overview. The
  sidebar has **API access** (base URL, API keys, copy-only tool snippets; D4), **Desktop app** (OS switch, download, "Open in app", server address, every
  installer: macOS .dmg, Windows .msi x64/ARM64, Linux AppImage/.deb/.rpm), the metrics tabs
  (Overview, Cost and tokens, Performance, Reliability, Accounts, People; shared header with scope
  Me / My group, time range, "Open full metrics"; the metrics tool is never named) and, for
  admins, nothing extra: administration happens in the LiteLLM admin site (D17). Members only see
  their own group; admins also get "All groups". Sharing quick actions and notifications live in the desktop app. Mockup: `mockups/web/` (web client) and `mockups/web/#/keycloak`
  (Keycloak login theme).
- **One installer for every team.** No server address, domain or group is compiled into the app.
  "Open in app" hands it a one-time code (D14); otherwise the user types the server address once.
  Everything else (group, accounts, models, policies) comes from the API.
- Both use the same tokens, three themes and quota colours (`ui-contract.md`). The default theme
  is the system setting (light or dark; "more contrast" picks high contrast); users can choose
  light, dark or high contrast, remembered per device. People, groups
  and roles stay in Keycloak.

### D13. Mockup first, copied 1:1
Both mockups are approved before implementation. The specs follow them exactly and the live
clients copy their screens, copy, components and tokens 1:1. The UI never names internal
tooling: the metrics view is "metrics", not the vendor name.

### D14. Web and API security
- **Nothing public in the web client.** Every page, every API route, the metrics tool and the
  installer downloads require a valid session; unauthenticated requests get 401 or a redirect to
  Keycloak's login. Installers are served through short-lived signed URLs.
- **Sign-in is Keycloak's login page with a KeyConnect theme.** Served under `/auth` on the same
  domain (Keycloakify or a FreeMarker theme, same tokens), so it reads as part of the site. It
  renders the split page (headline, description, app screenshot, animated quota bars, then the
  form): `login`, error states, `login-otp`, `login-reset-password`, GitHub / SSO identity-provider
  links, `webauthn-authenticate`. Mockup: `mockups/web/#/keycloak`. Keycloak's frame protection
  stays on (no iframe). KeyConnect code never receives passwords or OTP codes; no password grant.
  Brute-force detection, lockout and password policy are Keycloak's. After login Keycloak
  redirects to the web client; sign-out ends the Keycloak session (RP-initiated logout).
- **Keycloak OIDC, Authorization Code + PKCE.** The web frontend uses a backend-for-frontend:
  tokens stay on the server; the browser holds only a `__Host-` session cookie (HttpOnly, Secure,
  SameSite=Strict). No tokens in localStorage or URLs. Short access tokens, rotating refresh
  tokens, idle and absolute session timeouts, back-channel logout from Keycloak.
- **Second factor and step-up.** MFA is configurable in Keycloak (WebAuthn/TOTP); the LiteLLM admin
  site's Keycloak client requires a second factor and a recent authentication (`max_age`).
- **Desktop app.** Signs in as a public OIDC client with PKCE via the system browser and a
  loopback redirect. "Open in app" uses a single-use, 60-second code bound to the user and
  exchanged over TLS; no tokens in the `keyconnect://` link. Refresh tokens live in the OS keychain.
- **Authorization on the server, per request.** Group isolation (D11) and the admin role are
  checked on every API call and metrics query from the token, never from client input. The
  metrics tool sits behind the same auth proxy with the group as tenant filter.
- **Browser hardening.** Strict CSP (no inline script, `frame-ancestors 'none'`), HSTS with
  preload, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, CSRF token on
  state-changing requests, CORS locked to the site origin.
- **Abuse and audit.** Rate limits on sign-in, API and key endpoints; provider credentials and
  API keys encrypted at rest and never returned after creation; every admin change, grant and
  key action goes to the audit log.

### D15. Desktop app: Rust (Tauri 2), thin client, provider logic on the server
- **Rust core, not a wrapped website.** Tray, notifications, OS keychain, loopback OAuth
  listener, `keyconnect://` deep link, auto-update and all networking are Rust (`client/src-tauri`).
  The window renders the approved mockup (`mockups/app/`) in the OS webview as a local,
  bundled view (no remote pages, no Node runtime, strict CSP). This keeps D13 (copied 1:1) and the
  three themes and accessibility of the mockup, at ~10 MB per installer.
- **Why not Python:** PySide/PyInstaller bundles are 60-120 MB, start slowly, often trip Windows
  antivirus, need per-OS signing work and have weak Windows ARM64 support. Python stays where it
  must be: the LiteLLM plugin and `keyconnect-api`.
- **Why not fully native Rust UI (Slint/egui/iced):** the mockup would be redrawn in a second UI
  language, accessibility and high contrast are weaker, and tray/updater/bundling are separate
  crates. Revisit only if the webview is rejected.
- **Provider OAuth runs on the server, not in the app.** The app asks `keyconnect-api` to start a
  login, opens the returned authorize URL in the system browser, catches the redirect on the
  loopback port the provider expects (or shows the device code), and posts the code back. Token
  exchange, refresh, provider definitions (D6) and quota fetchers live once, in Python. A new or
  changed provider ships with a server update, not an app release. Replaces the earlier
  `@earendil-works/pi-ai` desktop dependency.
- **Server API contract:** OpenAPI from `keyconnect-api`; the Rust client is generated from it and
  checked in CI, so a server change that breaks the app fails the build.

### D16. Deployment: one Docker Compose stack, installers shipped with each release
- **Stack on the remote server (Docker Compose, one `.env`, pinned `KEYCONNECT_VERSION`):**
  - `proxy`: Caddy with automatic TLS. Routes `/v1` to LiteLLM; `/api`, `/` and the web frontend to
    `keyconnect-api`; `/auth` to Keycloak; `/metrics` to Grafana behind the auth proxy.
  - `litellm`: `FROM` the official LiteLLM image by digest plus only the `keyconnect-plugin`
    package and config (no source changes, D1).
  - `keyconnect-api`: Python (uv, FastAPI). KPI API, BFF sessions, LiteLLM sync and reconcile (D17), catalog job, provider
    OAuth (D15), and serves the built web frontend and the installers.
  - `keycloak`: `FROM` the official image plus the KeyConnect login theme, pre-built (`kc.sh build`).
  - `postgres` (separate databases for LiteLLM, KeyConnect, Keycloak), `redis` (LiteLLM routing
    state across workers, rate limits), `prometheus`, `grafana`.
  - `migrate`: one-shot job that runs schema migrations before the services start.
- **Installers are built in CI, never on the server.** macOS (.dmg, signed and notarized) needs a
  macOS runner and Windows (.msi x64/ARM64, signed) a Windows runner; Linux (AppImage/.deb/.rpm)
  builds on Linux. Docker can't build or sign the macOS and Windows installers.
- **One release = images + installers with the same version.** On a version tag CI builds
  multi-arch images (amd64/arm64), the installers, `SHA256SUMS` and the signed Tauri update
  manifest, then publishes them to the registry. The installers go into a `keyconnect-installers`
  image, a scratch image holding only the files. The installers are generic (D12), so the same
  files serve every deployment.
- **Deploy and update:** `docker compose pull && docker compose up -d`. An init step copies the
  installers into the `downloads` volume. `keyconnect-api` serves them through short-lived signed
  URLs (D14) and serves the app's update manifest, so installed apps update from their own server.
  The app and server versions match, and the server returns the minimum app version it accepts.
  Images and installers are signed (cosign / OS code signing). A new version arrives as a pull
  request from the daily scan (Renovate), merged only after CI passes; rollback is a revert (D17).
- **Operations:** health checks on every service, nightly Postgres dumps to a mounted backup
  path, secrets from `.env` or Docker secrets (never in images), logs to stdout.

### D17. One admin interface: the LiteLLM admin site
- **No admin pages in KeyConnect, and no link to admin.** Admins use LiteLLM's own admin site,
  unchanged, at its own URL (`gateway.<domain>`), with our logo and favicon (`UI_LOGO_PATH`,
  `UI_LOGO_PATH_DARK`, `LITELLM_FAVICON_URL`). Neither the web client nor the desktop app links
  to it; admins bookmark it. The desktop app's admin screen is removed too.
- **Access:** Keycloak SSO (the same realm as KeyConnect), `keyconnect-admin` role only, also
  enforced by the proxy; within LiteLLM's 5 free SSO users. Members never see it.
- **Where each admin job lives:**
  - *Accounts* are LiteLLM deployments. `keyconnect-api` writes each one with
    `model_info` fields `kc_account`, `kc_owner`, `kc_group`, `kc_plan`, `kc_token_expires`,
    `kc_status`, `kc_windows`; LiteLLM shows them on the deployment's detail and raw JSON
    (verified on v1.109.1). Health, test connection, disable and delete are LiteLLM's; KeyConnect
    respects an admin's disable or delete (never re-enables or recreates) and puts back only edits
    to the credentials and `kc_*` fields.
    Sign-in reminders and quota cooldowns are automatic; owners act in the desktop app.
  - *People and groups:* Keycloak, synced into LiteLLM teams and users.
  - *Sharing rules* (highest limit, default limit for new accounts, biggest gift, leftovers
    margin, ask expiry, lower limits per provider): Keycloak group attributes, with realm
    defaults; read by `keyconnect-api` at each sync.
  - *Gateway updates:* the daily scan opens a pull request; CI runs the conformance suite; a person
    merges, and rollback is a revert.
  - *Settings* (Keycloak, model sources, benchmark key, notifications): deployment config and
    secrets, changed through git.
  - *Audit:* Keycloak admin events, git history of config, and `keyconnect-api`'s structured log
    (who, what, before, after), kept 1 year.
  - *Traffic, spend, logs, models, aliases, fallbacks, guardrails, MCP, cache:* LiteLLM.
  - *Account and quota metrics:* the shared Metrics pages, which everyone sees.
- **One owner per thing:** Keycloak owns people, groups and sharing rules; `keyconnect-api` owns
  keys, limits, accounts and the model map in LiteLLM, reconciles every 5 minutes, puts back
  conflicting edits and logs them; LiteLLM owns aliases, fallbacks, guardrails, MCP and cache.

## Risks / Trade-offs

- Sharing consumer subscriptions may violate provider ToS → opt-in, private by default.
- Anthropic may reject subscription tokens without Claude Code's format → harness concern;
  conformance tests record what is accepted.
- models.dev is a community catalog → validation, last-good copy, LiteLLM baseline, OpenRouter
  fallback.
- Model map reload across workers → served map URL + `/reload/model_cost_map` (D3); verify the
  reload reaches every worker in the conformance suite.

## Open Questions

Resolved:
- One Keycloak group per user (D11).
- Subscription sign-in order: Claude Pro/Max, then Google AI Pro (Gemini), then Kimi Coding, then
  the rest of 9router's list (D6).
- Host and domain: configurable, `keyconnect.example.com` placeholders until the operator decides.
- Sticky routing: LiteLLM's built-in deployment affinity (verified on v1.109.1,
  `docs/research/litellm-extension-points.md`); we add only the account-choice strategy.

Still open (tracked as verify tasks, none changes what gets built):
- Empty-200 check (#6), outbound proxy per account (#8), SSRF guard / trusted client IP (#9).
- Code-signing identities: Apple Developer ID (notarization) and a Windows signing certificate or
  Azure Trusted Signing.
- Artificial Analysis terms for caching and showing data to many users.
- Verify: wildcard deployments with the served model map; pi dynamic refresh for a custom provider.
