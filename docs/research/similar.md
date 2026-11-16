# Similar projects: LLM key routers / proxies / gateways

Method: `gh repo view`, `gh api repos/X/license` and README greps (snapshot dates ≈ 2026-11-16).
Language, SPDX id, stars and last push are **verified via gh**. Feature cells come from README greps plus general knowledge. Cells marked `?` are unverified, and `~` means partial or my inference. Verify before relying on them.

## Comparison table

| Project | Lang | License (SPDX) | Stars | Last push | Inbound protocols | OAuth sub accounts | Sticky routing | Pooling / sharing | Quota / usage KPIs | Prometheus / Grafana | Desktop / central sync |
|---|---|---|---|---|---|---|---|---|---|---|---|
| decolua/9router | JS | MIT | 32.5k | 2026-11-16 | OpenAI-compat (+Claude/Gemini?) | Yes (Claude, Codex, Copilot, Antigravity, ...) | round-robin / priority; sticky ? | multi-account round-robin per provider, fallback | real-time quota + reset countdown | ? | "Cloud Sync" across devices |
| BerriAI/litellm | Python (+Rust core) | NOASSERTION: MIT, except `enterprise/` under a commercial license | 63.3k | 2026-11-16 | OpenAI, Anthropic-native, pass-through | ~ (GitHub Copilot / ChatGPT subscription providers) | session/deployment affinity ~ | router with load balancing, virtual keys, teams | spend per key/team/user | Prometheus (callback; some features enterprise) | central proxy + DB; no desktop |
| router-for-me/CLIProxyAPI | Go | MIT | 58.7k | 2026-11-16 | OpenAI, Gemini, Claude, Codex | **Yes** (Codex, Claude Code, Gemini, Grok, Antigravity...) | ~ (session-based pinning?) | multi-account round-robin, per-provider | separate usage service (SQLite + dashboard) | ? | EasyCLIProxyAPI desktop GUI; usage service with periodic sync |
| musistudio/claude-code-router | TS | MIT | 38.2k | 2026-11-16 | Anthropic Messages (for Claude Code) -> any | ~ | no | credential pools; client keys with expiry | per-client request/token/image limits | ? | local control plane |
| Wei-Shaw/sub2api | Go | **LGPL-3.0** | 46.1k | 2026-11-16 | OpenAI Responses/Chat, Claude, Gemini, images (+async) | **Yes** (Claude, OpenAI/Codex, Gemini, Grok/xAI OAuth, setup tokens) | **Yes**, sticky sessions (`session_id` header) | "拼车" quota distribution; per-user keys, groups | per user/key quota and billing | ? | central server (PG/Redis) |
| Wei-Shaw/claude-relay-service | JS | MIT | 12.8k | 2026-11-13 | Claude, OpenAI, Gemini, Droid | **Yes** (Claude OAuth, Codex, Gemini, Droid) | **Yes**, sticky sessions (nginx note) | carpool (拼车) sharing among friends | per-key usage/cost | ? | central admin web |
| ding113/claude-code-hub | TS | MIT | 3.4k | 2026-10-22 | Claude Code, Codex (OpenAI) | ~ (mostly API keys / relays) | Session module | load balancing, user mgmt, circuit breaker | usage stats, limits (Redis) | ? | central (PG+Redis); price-sync |
| songquanpeng/one-api | JS (Go backend) | MIT | 37.4k | 2026-01-09 | OpenAI | No | No | channels with weights, key redistribution | token quotas, redemption codes | No | central |
| QuantumNous/new-api | Go | **AGPL-3.0** | 52.0k | 2026-11-16 | OpenAI, Claude, Gemini | ~ (Codex/Claude OAuth channels?) | channel affinity ~ | channels, groups, ratios | usage tracking, cost accounting | ~ | central |
| Portkey-AI/gateway | TS | MIT | 13.4k | 2026-05-25 | OpenAI-compat | No | No | config-based fallback/LB, virtual keys (hosted) | hosted analytics | ~ | central or hosted |
| maximhq/bifrost | Go | Apache-2.0 | 9.6k | 2026-11-16 | OpenAI-compat (+native SDK drop-ins) | No (OIDC for admins) | ~ | weighted keys, failover, virtual keys, budgets | budgets, logs | **Native Prometheus** | central; Gateway UI |
| tensorzero/tensorzero | Rust | Apache-2.0 | 11.7k | 2026-06-11 (**archived**) | OpenAI-compat + native | No | No | fallbacks, A/B experiments | observability (ClickHouse) | ~ | central |
| Helicone/ai-gateway | Rust | **GPL-3.0** | 646 | 2025-11-21 | OpenAI-compat | No | ~ health-aware LB | latency/P2C LB, rate limits | via Helicone | OTel / Prometheus ~ | central or sidecar |
| envoyproxy/ai-gateway | Go | Apache-2.0 | 2.4k | 2026-11-16 | OpenAI-compat on Envoy | No | via Envoy | upstream auth, token-based rate limit | token usage metrics | OTel/Prometheus via Envoy | k8s control plane |
| Kong/kong (AI Gateway) | Lua/Go | Apache-2.0 (some AI plugins enterprise?) | 44.4k | 2026-10-19 | OpenAI-compat via ai-proxy plugin | No | consistent-hash LB | plugin-based multi-provider | token analytics | Prometheus plugin; Grafana dashboards | Konnect / DB-less |
| Mirrowel/LLM-API-Key-Proxy | Python | NOASSERTION: `rotator_library` LGPL-3.0-only, `proxy_app` MIT | 562 | 2026-11-02 | OpenAI + Anthropic compat | Yes (Gemini CLI + others; local login tool) | ~ | key/credential pools, cooldowns | per-credential usage | ? | local; OAuth creds dir mounted |
| OpenRouter (hosted) | closed | proprietary SaaS | n/a | n/a | OpenAI, Anthropic-compat | No (BYOK only) | provider sticky/prompt-cache routing | pooled by OpenRouter; BYOK | dashboard, per-key limits | no | hosted |

## Per-project notes

### 9router (decolua) — the baseline
- MIT, JS, 32.5k stars. Aimed at "use every bit of subscription quota before reset".
- Round-robin or priority across accounts, auto-fallback on quota exhaustion, OAuth auto-refresh, real-time quota tracking with reset countdown, and cloud sync of config across devices.
- Steal: the quota-reset countdown, and fallback tiers (subscription -> cheap -> free).

### LiteLLM
- Python (Rust core being added), 63k stars. The license is mixed: MIT outside `enterprise/`, which has a commercial license (SSO, some audit and Prometheus-related features are gated, `?`). Check `enterprise/LICENSE` before reuse.
- Virtual keys, teams, budgets, router strategies (latency, usage, least-busy), and a deployment-level cooldown and retry model.
- Steal: the key -> team -> org budget hierarchy, a model-alias layer, and spend logs in Postgres.

### CLIProxyAPI (router-for-me)
- Go, MIT, 58.7k stars. Wraps CLI OAuth logins (Codex, Claude Code, Gemini, Grok, Antigravity) as OpenAI/Gemini/Claude/Codex-compatible APIs.
- Multiple accounts with round-robin. The standalone usage service stores data in SQLite with periodic sync and a built-in dashboard.
- A separate desktop client, EasyCLIProxyAPI, provides the GUI.
- Steal: separating the usage service from the proxy, and the per-provider OAuth login flows (the most complete set of the group).

### claude-code-router (musistudio)
- TS, MIT, 38k stars. A local control plane that routes Claude Code requests by scenario (background, think, long-context).
- Client keys carry expiry and local request/token/image limits.
- Steal: scenario-based routing rules and per-client-key expiry.

### sub2api (Wei-Shaw)
- Go, **LGPL-3.0**, 46k stars. Subscription-quota distribution platform ("拼车").
- Accounts can be OAuth, setup-token, or API key. It has sticky-session scheduling keyed on the `session_id` header (and nginx must be configured to pass underscore headers).
- Supports Grok via xAI OAuth, native Codex image endpoints for OAuth accounts, and async image tasks.
- Commercial note: LGPL permits use, but modifications to the library must stay open. Check the repo for added restrictions.
- Steal: sticky sessions plus per-user keys and groups bound to account pools.

### claude-relay-service (CRS)
- JS, MIT, 12.8k stars. The predecessor of sub2api in the same family. Supports Claude, OpenAI, Gemini and Droid subscriptions, with carpool sharing, an admin UI, and account-level overrides for OAuth accounts.
- Documents that sticky sessions break if the nginx proxy drops `session_id`.
- Steal: account-level override settings, and the ops caveats for sticky headers.

### claude-code-hub (ding113)
- TS, MIT, 3.4k stars. Claude Code and Codex proxy with load balancing, user management and usage stats.
- Built on Postgres (Drizzle) and Redis. Fail-open on Redis errors, circuit breaker, async batched request-log writes, and price-sync.
- Steal: the async batch log writer, the circuit-breaker design, and fail-open rate limiting.

### one-api / new-api
- one-api: MIT, JS/Go, 37k stars. Last pushed 2026-01, effectively in maintenance. Channels with weights, token quotas, redemption codes.
- new-api: **AGPL-3.0**, Go, 52k stars, a very active fork. It is network-copyleft: SaaS use means you must publish your modifications. The README describes it as OpenAI/Claude/Gemini compatible with usage tracking and cost accounting.
- Steal: the billing-ratio model (model ratio x group ratio), and redemption codes.

### Portkey gateway
- TS, MIT, 13k stars. Config-driven fallbacks, retries and load balancing, plus guardrails. The full control plane is hosted and commercial.
- Steal: declarative routing config (JSON strategy) and a guardrail hook.

### Bifrost (Maxim)
- Go, Apache-2.0, 9.6k stars. Claims under 200µs overhead at 5k RPS. It also covers MCP gateway and code mode, and virtual keys with budgets.
- Native Prometheus metrics and tracing. OIDC and directory sync are enterprise features.
- Steal: the performance engineering (zero-copy, pooled objects), the virtual-key budget model, and its Prometheus metric naming.

### TensorZero
- Rust, Apache-2.0, 11.7k stars, **archived** (2026-06). A gateway plus ClickHouse observability, evals and A/B experimentation.
- Steal: experiments over routing variants (A/B routing), and structured inference logging.

### Helicone ai-gateway
- Rust, **GPL-3.0** (copyleft, avoid embedding), 646 stars, stale since 2025-11. Health-aware load balancing (P2C with latency awareness).
- Steal: the algorithm only; do not copy the code.

### Envoy AI Gateway
- Go, Apache-2.0, 2.4k stars. Kubernetes-native: Envoy filters, token-based rate limiting, upstream auth injection.
- Steal: token-count-based rate limiting as a first-class concept, and the metrics conventions (OpenTelemetry GenAI).

### Kong AI Gateway
- Apache-2.0 core (44k stars), with `ai-proxy`, `ai-rate-limiting-advanced` and similar plugins. Some AI plugins are Enterprise-only (verify per plugin).
- Prometheus plugin and Grafana dashboards are official.
- Steal: a plugin chain and consistent-hash load balancing.

### LLM-API-Key-Proxy (Mirrowel)
- Python, 562 stars. Mixed license: `rotator_library` LGPL-3.0-only, `proxy_app` MIT.
- Key and credential rotation, cooldowns, Gemini CLI OAuth via a local interactive credential tool, and a `oauth_creds/` directory that gets mounted into Docker.
- Steal: the "log in locally, then mount or export credentials to the server" flow. It is a minimal version of desktop -> server key sync.

### OpenRouter (hosted reference)
- Closed SaaS. Unified API with provider routing, fallbacks and BYOK. Per-key credit limits, activity dashboard, and sticky routing to keep prompt caches warm.
- Steal: provider-preference and sort parameters in the request (`order`, `sort: price|latency|throughput`), and cache-aware sticky routing.

## Licensing quick guide
| Safe to copy code | Copy ideas only |
|---|---|
| MIT: 9router, CLIProxyAPI, CCR, CRS, CCH, one-api, Portkey | AGPL-3.0: new-api |
| Apache-2.0: Bifrost, TensorZero, Envoy AI GW, Kong core | GPL-3.0: Helicone ai-gateway |
| | LGPL-3.0: sub2api, rotator_library (linking only; keep modifications open) |
| | LiteLLM `enterprise/` directory: commercial license |

No project here sets a "non-commercial only" clause in its license text. The restrictions are copyleft (AGPL/GPL/LGPL) or LiteLLM's enterprise directory.

Terms-of-service caveat: reselling or sharing Claude Max, Codex or Copilot subscriptions across people likely violates provider ToS even where the code license is permissive. This is a legal risk independent of the code license.

## Best ideas to Frankenstein

1. **Sticky routing done right** (sub2api / CRS / OpenRouter / Kong)
   - Derive the affinity key from the client session id (`session_id`, Codex conversation id, or hash of system prompt + first message).
   - Map it to an account with a TTL (about 1h, refreshed on use). Persist the mapping in Redis or SQLite.
   - Break stickiness only on account failure, quota exhaustion or cooldown, and on re-pin carry the cache loss as a metric.
   - Do not rely on custom headers surviving proxies. Document nginx `underscores_in_headers on` or use hyphenated headers.
   - Prefer least-loaded among accounts when choosing the first pin, which gives you prompt-cache locality plus spread.

2. **Token-sharing rules between users of shared accounts** (sub2api / CRS / one-api billing)
   - Model it as: account pool -> group -> user key.
   - Each key gets a share cap (tokens/5h window, weekly cap, and concurrency), and each account has a safety reserve (say 10-20%) that only the owner can use.
   - Owner priority: the owner's own requests preempt guests, and guests are throttled first when the upstream 5h/weekly window is near exhausted.
   - Use a billing ratio (model weight x group ratio) so Opus tokens cost more than Haiku tokens against the same share.
   - Per-user fairness via weighted fair queuing rather than first-come-first-served.

3. **Local key-update notification** (Mirrowel / CLIProxyAPI / 9router auto-refresh)
   - A file watcher on the credentials directory, or an authenticated SSE/WebSocket channel, pushes "credential refreshed / revoked / re-login needed" events to the local desktop app.
   - Desktop notifications (OS-native) on: token refresh failure, account ban/limit hit, and key rotation by the central server.
   - Use atomic writes (tmp + rename) and a version counter on credentials to avoid races between CLI and proxy refreshes. Refresh tokens are often single-use, so only one process may refresh.

4. **Central key server + desktop client** (9router cloud sync, LLM-API-Key-Proxy local login -> mount)
   - The desktop client does the OAuth browser login locally, which avoids headless-server OAuth pain and keeps device fingerprint and IP consistent.
   - It uploads an encrypted credential blob (envelope encryption, per-device key) to the central server. The server issues short-lived virtual keys to consumers.
   - The server runs refresh and routing. Desktop is the source of truth for re-auth, with the server marking an account "needs-reauth" and notifying the owner.
   - Mind the risk: a central server holding refresh tokens is a high-value target, and the provider may flag datacenter IPs. Consider egress via the owner's desktop (reverse tunnel) for sensitive accounts.

5. **Usage KPIs bound to OAuth identity** (9router quota tracking, CLIProxyAPI usage service, claude-code-hub stats)
   - Key every metric on `(provider, oauth_subject/email hash, plan)` instead of only on API key. Show per account: tokens in/out/cache by model, 5h and weekly window utilisation, reset countdown, and 429 rate.
   - Per consumer: tokens by account, cost-equivalent at API list price (the "how much value did this subscription yield" KPI that 9router pitches).
   - Poll the provider's usage endpoints where they exist (Claude/Codex rate-limit headers, Gemini quota) and reconcile with local counts.
   - Store in SQLite for the desktop, Postgres/ClickHouse for central. Use async batched writes (claude-code-hub).

6. **Grafana** (Bifrost / Kong / Envoy / LiteLLM)
   - Expose `/metrics` with low-cardinality labels: `provider`, `account_id` (hashed), `model`, `status`, `group`. Do not label by user prompt or raw email.
   - Follow the OTel GenAI semantic names for token counters (`gen_ai.client.token.usage`) and add `quota_window_used_ratio`, `account_cooldown_seconds`, `sticky_hit_total`, `sticky_break_total{reason}`.
   - Ship a provisioned Grafana dashboard JSON: account utilisation heat-map, sticky hit-rate, per-user share burn-down, and alerts on reauth-needed and window >90%.

7. **Smaller steals**
   - Circuit breaker + fail-open on Redis (claude-code-hub).
   - Scenario routing rules (claude-code-router).
   - Declarative fallback config (Portkey) and request-level routing preferences (OpenRouter).
   - A/B routing experiments (TensorZero).
   - Token-based rate limiting (Envoy).
   - Redemption codes and ratio billing (new-api).
   - Performance discipline (Bifrost).

## Gaps and verification TODO
- `?` cells: confirm Prometheus support for 9router, CLIProxyAPI, sub2api and CRS by grepping code for `prometheus`/`/metrics`.
- Confirm the OAuth channel details in new-api and LiteLLM's subscription-provider support.
- Confirm the Kong enterprise-only plugins list.
- "sub2api" is Wei-Shaw/sub2api. `claude-code-hub` is ding113/claude-code-hub. The zsio/claude-code-hub path I tried first was not used, since the MIT copyright line names zsio but the repo resolves under ding113.
