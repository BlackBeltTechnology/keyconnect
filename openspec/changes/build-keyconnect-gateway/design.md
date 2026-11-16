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
Official LiteLLM image, no fork, no `litellm-enterprise`. A thin `keyconnect-plugin` uses
`CustomLLM`, callbacks, the pre-call hook, the routing strategy and `register_model`. All other
logic lives in `keyconnect-api`. LiteLLM *code* updates ship only as CI-tested images applied by
the admin; they are rare because model data no longer depends on them (D3).

### D2. Pass-through messaging, native dialect per model family
The proxy never rewrites prompts or imitates a client. Claude goes through `/v1/messages`
(`anthropic-messages`), OpenAI/Codex through `/v1/responses` (`openai-responses`), everything
else through `/chat/completions` (`openai-completions`). Reason: LiteLLM's `/chat/completions`
returns Claude signatures only in `thinking_blocks`, which pi's `openai-completions` client
ignores. Claude subscription tokens therefore only work for clients that send Claude Code's
format themselves; that is the harness's job.

### D3. Model catalog: models.dev hourly, registered into LiteLLM at runtime
- **Source:** `https://models.dev/api.json` (keyless; limits, prices, reasoning and effort levels,
  tools, modalities, release dates; verified 324 providers incl. Anthropic, OpenAI, Google,
  Copilot, Moonshot, Z.ai). Fallback: OpenRouter `/api/v1/models` (its prices are OpenRouter's,
  used only as a gap-filler). Baseline: the map bundled with the installed LiteLLM.
- **Availability per account:** each account's own token asks the provider's model list which
  models it may use (hourly, jittered, ETag where supported).
- **Pipeline:** `keyconnect-api` fetches hourly → validates (valid JSON, expected schema, no mass
  disappearance) → keeps last good copy on failure → converts to LiteLLM's schema (per-million →
  per-token prices, limits, capability flags, provider id mapping) → the plugin calls
  `register_model`. Merge rule: add new models, update fields models.dev knows, never delete
  LiteLLM-only details (long-context tiers, 1h cache price).
- **Routing at runtime:** each account is a wildcard deployment (`anthropic/*`, `openai/*`, …), so a
  new model id routes immediately; once registered, LiteLLM uses its metadata for the
  context-window check, max-token defaults and cost. Our quota hook reads the same catalog.
- **Unknown model** (routable, not yet in any source): works; context/price shown as unknown;
  USD caps use the provider sibling price, marked as estimate.
- No GitHub downloads, no LiteLLM setup at runtime.

### D4. Tools connect like any other provider
KeyConnect is one endpoint (`https://<server>/v1`) that speaks the OpenAI and Anthropic formats,
used with the user's own API key. Every tool adds it the normal way as a custom provider or
base-URL override: pi `models.json`, Claude Code `ANTHROPIC_BASE_URL`, Codex `config.toml`,
OpenCode, SDKs. KeyConnect does not touch tool configs; it shows the base URL and key and links
to setup guides. The server exposes the per-user model list (`/v1/models`, with context window,
max output, prices, reasoning, input types and native `api` per model) so tools that read it
stay current. Optional later: a small pi extension that refreshes pi's model list live from that
endpoint; not required.

### D5. Conformance suite gates every release
Exhaustive dialect types (nothing dropped silently: convert, passthrough, documented downgrade
or explicit 400), schema-coverage meta-test, golden fixtures recorded from real clients,
multi-turn thinking + tool tests driven by pi's own clients through the proxy, catalog
conversion tests, drift test (exposed metadata = LiteLLM's registered metadata), nightly
direct-vs-proxy parity.

### D6. Subscription accounts
OAuth login for every subscription provider 9router supports (Claude Pro/Max first), run on
the desktop, pushed to the server, encrypted at rest. Provider definitions (endpoints, client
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

### D8. Sharing unit follows the plan type
Subscription accounts share a **percentage** of each window (or of the monthly request allowance).
Metered, prepaid and unlimited accounts share a **USD cap or token cap** per period; the owner can
switch. Conversion via the price map: USD caps are exact per request; token caps count raw
tokens; displayed conversions are estimates from the account's recent mix. An owner shares
with their whole group (the "group share") and can grant extra to individual people in the same
group, usually in answer to a share request; a personal grant is used before the group share.
There are no cross-group shares (D11). Admins set per-user and global limits in the same units.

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

A group is a tenant. Each user belongs to exactly one group (assumed; confirm). Inside a group
everyone sees everyone: members, accounts, sharing and usage. Members can ask anyone in their
group for a share and grant shares only to people in their group. Nothing crosses groups: users
never see other groups' people, accounts or usage, and routing only uses accounts of the
caller's group. The server enforces this on every API, the KPI API and metrics. Admins (Keycloak
admin role) see all groups in the web console and set rules that apply to every group. There are
no visibility settings and no group-to-group grants. Metrics use the same Keycloak realm with
the group as the tenant boundary.

### D12. Two clients with separate jobs
- **Desktop app (everyone): the work.** One small window (Tauri) with tray and system
  notifications. Sign in (Keycloak in the browser), Accounts, Requests, Settings, and a quick
  Admin screen for admins. Owners connect a subscription and set a group share; members ask
  for a share of a specific account (percentage, duration, note); owners grant an adjustable
  amount (capped by the admin's minimum reserve), decline or revoke. Settings shows the base URL
  and the user's API key for tools (D4). Mockup: `mockups/app/`.
- **Web frontend (signed-in users): metrics, plus admin for admins.** Every page needs a
  Keycloak sign-in; signed-out visitors land on Sign in. Metrics has six tabs: Overview, Cost and
  tokens, Performance, Reliability, Accounts (quota use per account with the split bar) and
  People (usage per person). Every tab shares one header: scope "Me" or "My group", time range,
  and "Open full metrics" (the embedded metrics tool, never named in the UI). Members only ever
  see their own group; the server enforces this on every query. Admins also get "All groups"
  with a group filter, plus the admin console: overview, groups and users, all accounts (with
  account detail), sharing and limits, model catalog, routing, gateway updates, audit log and
  system settings. Account management, requests, keys and tool setup live in the desktop app.
  A Download app page (sidebar, plus a dismissible nudge on Overview) offers the signed installers
  for macOS (universal .dmg, notarized), Windows (.msi x64/ARM64, Authenticode) and Linux
  (AppImage, .deb, .rpm), preselects the visitor's OS, lists checksums and release notes, and has
  "Open in app": a `keyconnect://` link that hands the signed-in session and server address to
  the app so it signs in without a password. The app updates itself afterwards.
  Mockup: `mockups/web/`.
- Both use the same tokens, three themes and quota colours (`ui-contract.md`). People, groups
  and roles stay in Keycloak.

### D13. Mockup first, copied 1:1
Both mockups are approved before implementation. The specs follow them exactly and the live
clients copy their screens, copy, components and tokens 1:1. The UI never names internal
tooling: the metrics view is "metrics", not the vendor name.

## Risks / Trade-offs

- Sharing consumer subscriptions may violate provider ToS → opt-in, private by default.
- Anthropic may reject subscription tokens without Claude Code's format → harness concern;
  conformance tests record what is accepted.
- models.dev is a community catalog → validation, last-good copy, LiteLLM baseline, OpenRouter
  fallback.
- `register_model` may only reach one worker process → verify; alternative is serving a
  converted map URL to LiteLLM's own reload.

## Open Questions

- Exact semantics of a scoped group (see D11), sticky routing via LiteLLM `session_affinity` (#4),
  empty-200 check (#6), outbound proxy per account (#8), SSRF guard / trusted client IP (#9),
  desktop technology (#11), deployment shape and who operates the server (#13), provider
  order after Claude (#14).
- Does LiteLLM keep critical state in its own database, or do keys/usage live only in ours?
- Artificial Analysis terms for caching and showing data to many users.
- Verify: wildcard deployments + runtime `register_model`; `custom_auth` and callbacks without
  LiteLLM's DB; pi dynamic refresh for a custom provider.
