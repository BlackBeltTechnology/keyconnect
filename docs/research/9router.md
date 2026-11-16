# 9router — architecture distillation

Repo: `_research/9router` (github.com/decolua/9router, package `9router-app`). All paths below are relative to that repo root. Source of truth read: `CLAUDE.md`, `open-sse/`, `src/sse/`, `src/lib/db/`, `src/lib/oauth/`. Note `docs/ARCHITECTURE.md` is stale (still describes `db.json` + `src/app/api/sync/*`, neither of which exists any more — `ls src/app/api` has no `sync`/`cloud`).

---
## 1. Overview & stack

**What:** a local AI routing gateway + dashboard. One OpenAI-compatible endpoint (`/v1/*`) in front of ~130 provider registry entries (`ls open-sse/providers/registry` ≈ 130 files; categories: ~91 `apikey`, 25 `oauth`, 20 `freeTier`, 7 `webCookie`, 5 `free`). Does format translation, model-combo fallback, multi-account fallback, OAuth/API-key credential mgmt, token refresh, usage/cost tracking.

**Runtime/stack**
- Plain JavaScript ESM (no TS). Node ≥ 22 (`Dockerfile`: `node:22.23.4-alpine`), Bun supported (`package.json` scripts `dev:bun` etc.). `@/*` alias → `src/*` (`jsconfig.json`).
- Framework: Next.js 16 + React 19 (`package.json`) — App Router. `/v1/*` rewritten to `/api/v1/*` in `next.config.mjs`. Dashboard under `src/app/(dashboard)/dashboard/*` (Monaco editor, recharts, @xyflow/react, zustand, dnd-kit).
- `custom-server.js` wraps the Next standalone server: derives client IP from TCP socket and strips attacker-controlled `X-Forwarded-For` (trusted only from loopback proxy); tests in `tests/unit/custom-server-peer-headers.test.js`.
- Engine split: `src/sse/` = app-side glue (auth, account selection, handlers); `open-sse/` = provider-agnostic engine (translator, executors, combos, RTK, token refresh) "also usable standalone" (`open-sse/AGENTS.md`).
- **Storage:** SQLite, with an adapter fallback chain `bun:sqlite → better-sqlite3 (optionalDependency) → node:sqlite → sql.js` (`src/lib/db/driver.js`, `src/lib/db/adapters/`). Schema in `src/lib/db/schema.js` (SCHEMA_VERSION 2, WAL pragmas, additive auto-sync of columns via `syncSchemaFromTables`, migrations in `src/lib/db/migrations/`, backups `src/lib/db/backup.js`). Data dir `DATA_DIR` or `~/.9router` (`src/lib/db/paths.js`, `src/lib/dataDir.js`). Tables: `settings` (single JSON row), `providerConnections` (indexed cols + `data` JSON blob), `providerNodes`, `proxyPools`, `apiKeys`, `combos`, `kv`, `usageHistory`, `usageDaily`, `requestDetails`.
- **No encryption at rest** for credentials: grep for encrypt/cipher in `connectionsRepo.js` returns nothing; access/refresh tokens and API keys sit in the `data` JSON column of `providerConnections`.
- Legacy: `src/lib/localDb.js` is a compat shim re-exporting `src/lib/db/index.js`.
- **Deploy:**
  - Docker: `Dockerfile` (multi-stage Alpine, `npm run build`, standalone Next, pre-installs lazy runtime deps `wreq-js`/`playwright-core`), `docker-compose.yml` (service `9router` on :20128, volume `/app/data`, plus sidecar `headroom` compression service on 127.0.0.1:8787), `DOCKER.md`, `captain-definition` (CapRover), `start.sh`.
  - CLI launcher: separate npm package `cli/` (published as `9router`; `cli/cli.js`, `cli/src`, `cli/hooks`, own `package.json`/version) installs/starts server + tray.
  - Default port 20128; dashboard `/dashboard`, API `/v1`.
  - Tests: `tests/` (independent vitest package; ~938 pass/~64 fail baseline per `CLAUDE.md`; `tests/__baseline__/verify-*.mjs`).
- Heavy deps for a "router": Next, monaco, recharts, xyflow, SAML (`@node-saml/node-saml`), `node-forge` (MITM certs), `playwright-core` (lazy), `ws`, `sql.js`.

---
## 2. Provider catalogue

### Definition
- One file per provider in `open-sse/providers/registry/*.js`, default-exporting a declarative object. `open-sse/providers/registry/index.js` is auto-generated (static import list; `scripts/migrate-registry.mjs`). Template: `open-sse/providers/REGISTRY_TEMPLATE.js`; schema `open-sse/providers/schema.js`; aggregated in `open-sse/providers/index.js` (`PROVIDERS`), plus `capabilities.js`, `pricing.js`, `thinkingLevels.js`, `visionPatterns.js`, `catalogOverride.js`.
- Example `registry/codex.js`: `id`, `priority`, `alias:"cx"`, `display{name,icon,color,website,notice}`, `category:"oauth"`, `thinkingConfig{options,defaultMode}`, `transport{baseUrl:"https://chatgpt.com/backend-api/codex/responses", format:"openai-responses", forceStream, headers{originator, User-Agent codex_cli_rs/<ver>}, usage{url wham/usage…}}`, `models[{id,name,thinkingLevels,upstreamModelId,responsesLite}]`.
- Aliases: `resolveProviderId` (`src/shared/constants/providers.js`) maps short alias (`cx`, `kc`) → id. `FREE_PROVIDERS[id].noAuth` get a virtual `noauth` connection (`src/sse/services/auth.js`).
- Custom user-defined OpenAI/Anthropic-compatible nodes: `providerNodes` table (`src/lib/db/repos/nodesRepo.js`).
- Model catalogue / per-provider model lists: `open-sse/config/providerModels.js`, `open-sse/providers/models/`, dynamic fetchers `open-sse/services/{copilotModels,cursorModels,kiroModels,qoderModels,...}.js`; disabled models `src/lib/db/repos/disabledModelsRepo.js`.
- Provider families beyond chat: embeddings, image, video, STT, TTS, search, web-fetch, "systemone" (handlers in `open-sse/handlers/*`, routes `src/app/api/v1/{embeddings,images,videos,audio,search,web/fetch,systemone}`).

### Executors (`open-sse/executors/`)
- `default.js` handles any OpenAI-compatible provider; `base.js` is the base class; `index.js` maps provider→executor.
- Dedicated executors for non-OpenAI upstreams: `antigravity`, `gemini-cli`, `vertex`, `codex`, `github` (Copilot), `kiro` (AWS EventStream binary), `cursor` (protobuf, `utils/cursorProtobuf.js`, checksum), `bedrock` (SigV4, `utils/awsSigv4.js`), `azure`, `commandcode`, `windsurf`, `zed`, `qoder`, `trae`, `iflow`, `opencode*`, `ollama-local`, `minimax-code`, `xiaomi-*`, `codebuddy-*`, `devin-cli`, `grok-cli`, plus **web-cookie scrapers**: `chatgpt-web`, `gemini-web`, `grok-web`, `deepseek-web` (with PoW solver `open-sse/lib/deepseek-pow*.js`), `perplexity-web`, `muse-web`, `uc-web`, `veoaifree-web`. Browser automation: `services/browserPool.js`, `virtualDisplay.js`, `obscura.js`, `lazyRuntime.js` (downloads playwright/wreq-js on first use into `<DATA_DIR>/runtime`); TLS-fingerprint clients `grokTlsClient.js`, `opencodeTlsClient.js`.
- Client impersonation: `utils/claudeCloaking.js`, `claudeCliVersion.js`, `claudeSignature.js`, `opencodeFingerprint.js`, `codexInstructions.js` (config) — i.e. the project routes *subscription* OAuth tokens (Claude Code, Codex, Copilot, Gemini CLI, Antigravity, Kiro, Cursor…) by pretending to be the official CLI. Codex entry is flagged `deprecated: true, deprecationNotice: "RISK_NOTICE"` (ToS risk).

### Auth types (`authType` on a connection; registry `category`)
- `apikey` (static key, most providers), `oauth`, free/noAuth, web cookie (`webCookie`, user pastes session cookie), AWS (accessKeyId/secret or profile/SSO; `open-sse/shared/awsCredentials.js`), device-code and "import from local app" flows (Cursor/Kiro/Zed auto-import: `src/app/api/oauth/{cursor,kiro,zed}/auto-import`, listed in `ALWAYS_PROTECTED` of `src/dashboardGuard.js`).
- OAuth implementations: `src/lib/oauth/providers/*.js` (declarative: `flowType`, `buildAuthUrl`, `exchangeToken`, …) + `src/lib/oauth/services/*.js` (HTTP logic) + `src/lib/oauth/constants/oauth.js` (client IDs/URLs). Flow types observed:
  - `claude.js`: `authorization_code_pkce` (code_challenge S256).
  - `codex.js`: `authorization_code_pkce`.
  - `github.js` (Copilot): `device_code` (`requestDeviceCode`, polls with `urn:ietf:params:oauth:grant-type:device_code`), then exchanges GitHub token for a short-lived **copilotToken**.
  - `gemini-cli.js`, `antigravity.js`: `authorization_code` (Google, no PKCE), antigravity also resolves a `projectId` (`open-sse/services/projectId.js`).
  - Others: cline, clinepass, codebuddy, cursor, glm, grok-cli, iflow, kilocode, kimchi, kimi, kiro (incl. `kiroExternalIdp.js`), minimax-code, muse, nous, qoder, trae, windsurf, xai, xiaomi-mimo, zed, gitlab.
- Routes: `src/app/api/oauth/*` (authorize/exchange/poll), `src/app/api/providers/*` (connection CRUD, test, model fetch).

### Token storage & refresh
- Stored in `providerConnections.data` JSON (accessToken, refreshToken, idToken, expiresAt, projectId, `providerSpecificData` incl. `copilotToken`/`copilotTokenExpiresAt`, proxy settings, `enabledModels`), plaintext in SQLite.
- On-request refresh: `src/sse/services/tokenRefresh.js::checkAndRefreshToken` → `open-sse/services/tokenRefresh.js` (+ `tokenRefresh/providers.js`, `tokenRefresh/dedup.js` in-flight dedup) per provider (`refreshClaudeOAuthToken`, `refreshGoogleToken`, `refreshCodexToken`, `refreshGitHubToken`, `refreshCopilotToken`, `refreshKiroToken`, `refreshIflowToken`, `refreshNousToken`). A lead time per provider (`getRefreshLeadMs`, `TOKEN_EXPIRY_BUFFER_MS`). Before refreshing it re-reads DB and **adopts the newer refresh token** if another request already rotated it (comment: OpenAI rotates refresh tokens; reuse revokes the whole session).
- Persist via `updateProviderCredentials` (also `onCredentialsRefreshed` callback in `src/sse/handlers/chat.js`). Also reactive: on upstream 401 chatCore refreshes and retries once (`open-sse/handlers/chatCore.js` ~L440-485).
- Background proactive refresh: `src/sse/services/backgroundTokenRefresh.js` — every 5 min (`DEFAULT_INTERVAL_MS`), first tick after 10 s, refreshes OAuth connections expiring within 30 min (`BACKGROUND_REFRESH_LEAD_MS`), fail-open; started from `src/instrumentation.js`. Antigravity/gemini-cli flagged "sensitive".
- Cross-process credential coordination: `open-sse/services/oauthCredentialManager.js`.

---
## 3. Request pipeline

### Inbound endpoints (`src/app/api/`)
- `v1/chat/completions` (+ alias `v1/api/chat`), `v1/responses` (OpenAI Responses; also root `/responses`, `/codex` rewrites), `v1/messages` (Anthropic), `v1beta/models/[...path]` (Gemini generateContent/streamGenerateContent), `v1/models`, `v1/embeddings`, `v1/images`, `v1/videos`, `v1/audio` (STT/TTS), `v1/search`, `v1/web/fetch`, `v1/systemone`. `src/proxy.js` / `src/dashboardGuard.js` = middleware (public prefixes `/v1`, `/v1beta`, `/api/v1`, `/codex`, `/responses` with their own key auth).
- Source-format detection: `open-sse/translator/formats.js::detectFormatByEndpoint` (`/v1/responses`→openai-responses, `/v1/messages`→claude, chat completions with `input[]` → openai because Cursor CLI sends Responses body there); otherwise body sniffing.
- Client detection / Claude-Code hacks: `open-sse/utils/clientDetector.js`, `bypassHandler.js` (answers Claude Code title/warmup requests locally, `ccFilterNaming` setting), `modelMarkers.js` (strips `[1m]` context marker from model name).

### Control flow
`route` → `src/sse/handlers/chat.js::handleChat`:
1. parse JSON; strip `[1m]` marker; `resolveSessionIdentity` (`open-sse/utils/sessionManager.js`).
2. if `settings.requireApiKey`, validate `Authorization: Bearer`/`x-api-key` against `apiKeys` table. (Default is **no key required** – "local mode".)
3. `getKeyAccessContext/enforceKeyAccess` (`src/sse/services/keyAccess.js`) per-key combo/model allow-list.
4. bypass for naming/warmup; `detectRequiredCapabilities(body)` (vision/pdf/tools).
5. `getComboModels(model)` → if combo → `handleComboChat` / `handleFusionChat` (`open-sse/services/combo.js`), else `handleSingleModelChat`.
6. `handleSingleModelChat`: `getModelInfo` (alias/combo/provider resolution, `src/sse/services/model.js`), then `while(true)` loop: `getProviderCredentials` → `checkAndRefreshToken` → `handleChatCore` → on failure `markAccountUnavailable` + exclude connection + retry next account.
7. `open-sse/handlers/chatCore.js` (544 lines + `chatCore/{streamingHandler,nonStreamingHandler,sseToJsonHandler,requestDetail}.js`): detect source format, apply token-saving pre-hooks, translate request, executor.execute, 401 refresh-retry, stream setup, usage logging.

### Translator engine (`open-sse/translator/`)
- Hub-and-spoke: **OpenAI chat format is the pivot**. Registry `register(from,to,reqFn,respFn)` keyed `from:to` in `open-sse/translator/index.js`; translators self-register on import (must be imported in index.js). Exact pair registered ⇒ direct route that skips double hop (used for `claude:kiro`).
- Formats (`translator/formats.js`): openai, openai-responses, claude, gemini, gemini-cli, antigravity, vertex, kiro, cursor, ollama, commandcode.
- **Request translators** (`translator/request/`):
  - claude→openai, claude→kiro (direct)
  - gemini→openai, gemini-cli→openai, antigravity→openai
  - openai-responses→openai, openai→openai-responses
  - openai→claude, openai→gemini, openai→gemini-cli (wrapped in CloudCode envelope), openai→antigravity, openai→vertex, openai→kiro, openai→cursor, openai→ollama, openai→commandcode
- **Response translators** (`translator/response/`, streaming chunk-by-chunk):
  - claude→openai, gemini/gemini-cli/antigravity/vertex→openai, kiro→openai, kiro→claude, cursor→openai, ollama→openai, commandcode→openai, openai-responses→openai, openai→openai-responses, openai→claude, openai→antigravity
- So a Claude client (`/v1/messages`) hitting an OpenAI-style provider goes claude→openai (req) and openai→claude (resp); Gemini client to Claude provider goes gemini→openai→claude.
- Helpers in `translator/concerns/`: `toolCall.js` (ensure tool call ids, fix missing tool responses), `image.js`, `modality.js`, `reasoning.js`, `thinking.js`, `thinkingUnified.js` (`applyThinking/captureThinking`), `finishReason.js`, `usage.js`, `paramSupport.js`, `prefetch.js`, `claudeMessage.js`, `kiroConversation.js`; `translator/formats/{claude,openai}.js` (prepare/filter); `translator/schema/` (role constants — "never hardcode role strings"). `open-sse/config/defaultThinkingSignature.js`, `services/thoughtSignatureStore.js` keep Gemini/Claude thought signatures across turns.
- Capability-driven mutation: `stripContentTypes` per model `strip[]`; unsupported modalities → placeholder (history media stripped, only trailing user turn pins capabilities — `combo.js::trailingUserItems`); `capacityAdapter.js` adds a vision/pdf-capable model when target lacks it.

### Streaming/SSE
- `open-sse/utils/stream.js`: `createSSEStream`, `createSSETransformStreamWithLogger(targetFormat, sourceFormat, provider, reqLogger, toolNameMap, model, connectionId, body, onStreamComplete, apiKey, …)` (translating) and `createPassthroughStreamWithLogger` (same-format passthrough); `SSE_HEADERS_NO_BUFFER`. `utils/streamHelpers.js` ensures stream tool-call ids. `onStreamComplete` writes usage after stream end.
- Providers that only stream (Codex `forceStream:true`) → `transformer/streamToJsonConverter.js` / `chatCore/sseToJsonHandler.js` convert back for non-stream clients. Responses API: `transformer/responsesTransformer.js`, `handlers/responsesHandler.js`.
- Binary upstreams (Kiro EventStream `utils/awsEventStream.js`, Cursor protobuf, CommandCode NDJSON) are decoded in their executors, not the translator.
- Combo peek: before committing to a combo member with a 2xx stream, `peekComboResponse` reads the stream for real content (Gemini aborts like MALFORMED_FUNCTION_CALL return 200 + empty). `open-sse/services/emptyFailover.js`.

### Tools / images / reasoning
- Tool calls translated both directions with id repair; Claude tool-name cloaking (`claudeCloaking.js`/`decloakStreamChunk`) and tool-name restore; Codex tool schema fix `utils/codexToolSchema.js`; synthetic tool-calling for web providers `translator/webTools.js`, `deepseekWebTools.js`.
- Images: `concerns/image.js`, `modality.js`; image generation core `handlers/imageGenerationCore.js` + `handlers/imageProviders/`.
- Reasoning/thinking: unified `thinkingConfig` per provider (registry), `providerThinking` setting, `thinkingLevels.js`, thinking-signature handling, `reasoning_content` mapped to/from Claude thinking blocks / Gemini thought parts.

---
## 4. Routing

Two layers: **(A) model combos** (pick provider/model) and **(B) account selection** (pick connection within a provider). Plus a "smart" LLM-router and "fusion" mode.

### 4A. Combos (`open-sse/services/combo.js`, 905 lines; config `src/lib/db/repos/combosRepo.js`, `src/lib/comboPresets.js`, `src/app/api/combos`)
- A combo = named ordered list of `provider/model` strings (`combos.models`). Requesting `model: "<comboName>"` expands it (`getComboModels`, `src/sse/services/model.js`). Nested combos are supported (`handleSingleModelChat` re-checks for combo).
- Strategy resolved per combo: `settings.comboStrategies[name].fallbackStrategy` → `settings.comboStrategy` → `"fallback"`. Values: `fallback`, `round-robin`, `smart`, `fusion`.
- **fallback**: try members in listed order.
- **round-robin** (`getRotatedModels`): module-level `Map comboRotationState` `{index, consecutiveUseCount}` keyed by combo name. Each call rotates the list to start at `index`; increments `consecutiveUseCount`; when it reaches `stickyLimit` (`settings.comboStickyRoundRobinLimit`, default 1) advances `index` mod N and resets count. Remaining members are still the fallback tail.
- **smart**: an LLM "router model" (`src/sse/services/systemoneRouter.js::resolveSmartChoice`) picks a member with a confidence; session-sticky choice cached per `(comboName, sessionId)` (`getStickyComboModel`/`clearStickyComboSession`); policies `smart`, `per-turn`, `strict`, `smart-switch-70/90`, `custom` threshold.
- **fusion** (`handleFusionChat`): fan out to a panel of models then a judge model merges (tools stripped for panel members).
- Auto-switch by capability (`reorderByCapabilities`): members that satisfy required modalities float to the front.
- Loop: for each member `handleSingleModel`; on 2xx peek for content (empty → next unless "no-retry" finish reason or last); on error `checkFallbackError(status,text,0,provider)`:
  - `shouldFallback=false && !requestScoped` → return the error as-is (no fallback);
  - `requestScoped` (4xx other than 401/402/403/429 — context overflow, validation) → next member **with no cooldown**; if nobody serves, return the first request-scoped response;
  - 502/503/504 with cooldown ≤5 s → `await sleep(cooldown)` then next member;
  - else next member. Everything failed → 503 (or lastStatus) with `earliestRetryAfter` (`unavailableResponse`).

### 4B. Account selection (`src/sse/services/auth.js::getProviderCredentials`, exact algorithm)
1. A **process-wide promise mutex** `selectionMutex` serialises *all* selection calls (every provider, one lock) — in-process only.
2. Resolve alias→providerId. If provider is noAuth/free → return virtual `noauth` connection (with optional proxy-pool rotation).
3. Load active connections: `getProviderConnections({provider, isActive:true})` (sorted by `priority` in `src/lib/db/repos/connectionsRepo.js`).
4. Filter out: ids in `excludeSet` (already failed this request); connections where `isModelLockActive(c, model)` (flat field `modelLock_<model>` or `modelLock___all` in the future); Codex connections whose `providerSpecificData.enabledModels` excludes the model; Antigravity connections whose in-RAM live quota cache says `remainingPercentage<=0` and `resetAt` future.
5. If none left: if any locks → return `{allRateLimited:true, retryAfter: earliest lock expiry}` (caller emits 503 + retry-after); else `null` (→ 404 "No active credentials" or last error).
6. Strategy = `settings.providerStrategies[provider].fallbackStrategy` || `settings.fallbackStrategy` || **`fill-first`**.
   - `preferredConnectionId` pin (when given) wins.
   - **fill-first**: `availableConnections[0]` (lowest priority number) — everyone else idle until it gets a lock.
   - **round-robin with stickiness** (`stickyRoundRobinLimit`, default 3 — `settingsRepo.js` L14): sort available by `lastUsedAt` desc → `current` = most recently used. If `current.consecutiveUseCount < stickyLimit` → reuse it, write `lastUsedAt=now, consecutiveUseCount+1`. Else pick **least-recently-used** (never-used ones first, tie-break `priority`), write `lastUsedAt=now, consecutiveUseCount=1`. State is persisted **on the connection row** (SQLite), so stickiness survives restart *by DB* (see weaknesses for the caveat).
7. Resolve per-connection proxy config (`src/lib/network/connectionProxy.js`, proxy pools with rotate strategy) and return credentials incl. `_connection` snapshot.

### Failure handling / cooldowns
- Caller loop in `handleSingleModelChat`: on non-success → `markAccountUnavailable(connectionId, status, errorText, provider, model, resetsAtMs)`; if `shouldFallback` add id to `excludeConnectionIds` and `continue` to pick the next account; else return the error response to the client.
- `checkFallbackError` (`open-sse/services/accountFallback.js`) + rules in `open-sse/config/errorConfig.js::ERROR_RULES`, checked top-to-bottom, **text rules first**: provider-specific (codex "model is not supported…" 30 min; codebuddy-intl "request illegal" backoff; nvidia "degraded" 15 min model-scoped), generic substrings `no credentials` (2 min), `request not allowed` (5 s), `improperly formed request` (2 min), and backoff for `rate limit`, `too many requests`, `quota exceeded`, `insufficient credit`, `credit balance is too low`, `capacity`, `overloaded`. Then status rules: 401/402/403/404 → 2 min; 429 → backoff. Unmatched 4xx (≠401/402/403/429) → request-scoped (no cooldown). Anything else (5xx, network) → `TRANSIENT_COOLDOWN_MS` = 30 s.
- Backoff: `BACKOFF_CONFIG{base:2000ms, max:5min, maxLevel:15}`; `getQuotaCooldown(level)=min(2000·2^(level-1), 300000)`; `backoffLevel` persisted on the connection, reset to 0 only when *no active locks remain* after a success (`clearAccountError`).
- Provider-reported exact resets override backoff: `resetsAtMs` (Codex `usage_limit_reached.resets_at`) capped at 30 min (`MAX_RATE_LIMIT_COOLDOWN_MS`); GitHub Copilot 402 "you've reached your additional usage limit" → locked until 1st of next UTC month, account-wide (`githubMonthlyResetMs`); Antigravity 409/429 → `handleAntigravityQuotaError` (`src/sse/services/antigravityQuota.js`) queries live quota API, stores per-model exhaustion **only in RAM** until `resetAt` (no cap), plus "consecutive strikes" breaker cleared on success.
- Lock is per **model** (`modelLock_<model>` flat key on the connection JSON; `modelLock___all` when model unknown) — a 429 on gpt-5 doesn't lock gpt-4o on the same account. Success clears that model's lock + lazily clears expired ones.
- 429 detection: HTTP status 429 *or* substring matches on the error text (so a 200-with-error-body isn't detected, and a 400 containing "rate limit" is). No parsing of `Retry-After`/`x-ratelimit-*` headers in the generic path (only provider-specific hooks like Codex/Antigravity), so cooldown is guessed by exponential backoff.
- Quota exhaustion: no pre-emptive budget tracking in the router itself (no per-account token/$ budget) — it learns exhaustion reactively from errors, except Antigravity (quota cache) and usage-fetchers for dashboard display (`open-sse/services/usage.js`, `services/usage/`, registry `transport.usage`).

### Weaknesses of the routing design (concrete)
1. **Mutex covers selection only, in-process, single global lock.** `selectionMutex` serialises every provider's selection (throughput coupling) and doesn't protect multi-process/multi-instance deployments (Next.js workers, Docker replicas sharing a volume). The read-modify-write of `lastUsedAt`/`consecutiveUseCount`/`modelLock_*` goes through `updateProviderConnection` (merge into `data` JSON) with no row version → lost updates across processes; also `markAccountUnavailable` re-reads connections then writes separately from selection.
2. **Concurrent in-flight requests don't count.** Counter increments at *selection* not at completion; with a sticky limit of 3, a burst of 20 parallel requests still sequentially assigns by the mutex, but "consecutive use" is not in-flight aware, and a stuck/long stream is not considered. No concurrency cap per account.
3. **Stickiness semantics are odd**: "current" = most-recently-used *available* account, not a stored pointer. If the current account gets locked, the next LRU becomes current and starts at count 1 — OK — but any request routed via a different provider path / `preferredConnectionId` / test call changes `lastUsedAt` and thus steals "current". Combo rotation state (`comboRotationState`) and smart-session stickiness (`getStickyComboModel`) are plain in-memory `Map`s → **lost on restart**, not shared across processes, and unbounded (no TTL visible for per-session keys). Account-level stickiness persists in SQLite but only as a side effect of timestamps.
4. **Lock fields stored as flat dynamic JSON keys** (`modelLock_<model>`) on the connection blob → unbounded key growth (every model ever hit), lazy-cleaned only on success; table can't be queried/indexed by lock state; `getProviderConnections` loads and filters all connections every request (no caching, though SQLite is local).
5. **Cooldown handling is heuristic**: fixed 2 min for 401/402/403/404 (a revoked token and a transient auth hiccup are treated identically; a 401 doesn't force a refresh-and-retry except in chatCore's separate path); 30 s for every unknown 5xx; text-substring matching is brittle ("capacity", "rate limit" in unrelated 400 bodies); provider cooldown cap 30 min discards true 5-6 h Codex windows so the account is re-hit every 30 min (each retry burns a request and re-escalates).
6. **Fallback in combos doesn't share account state**: `checkFallbackError(status,text,0,provider)` in combo.js uses `backoffLevel=0` and doesn't mark anything; account marking happens inside the single-model call, so a combo member can be retried on every request even when all its accounts are locked (cheap, but logs noise and 503 waits ≤5 s).
7. **No streaming mid-flight failover**: once a stream has started, errors can't switch account; only peek-before-commit in combos mitigates empty responses (timeout "peek deadline; committed").
8. **Quota exhaustion invisible until failure** for most providers → first request after exhaustion pays the failed round trip; cost/quota per account isn't compared.
9. Default `fill-first` plus `requireApiKey` off by default means a fresh install is unauthenticated on `/v1` unless exposed only to loopback (`dashboardGuard.js` handles remote requests; see §5).
10. Infinite `while(true)` loop terminates only via exclude set growth — fine, but a provider with `noauth` virtual connection returns the same id every time (excluded set ignored for noauth → possible spin; guarded by markAccountUnavailable returning shouldFallback:false for `noauth`).

---
## 5. Account/key management

- **Multiple accounts per provider**: each is a `providerConnections` row (`id`, `provider`, `authType`, `name`, `email`, `priority`, `isActive`, JSON `data`). CRUD `src/lib/db/repos/connectionsRepo.js`; API `src/app/api/providers/*`; dashboard `src/app/(dashboard)/dashboard/providers`. Ordering via `priority` (drag/drop with dnd-kit). Per-connection: custom proxy (URL / proxy-pool id / noProxy / strictProxy / vercel relay — `src/lib/network/connectionProxy.js`, `proxyPoolsRepo.js`), `enabledModels` (Codex), disabled models (`disabledModelsRepo.js`), display name, test status (`testStatus`, `lastError`, `errorCode`, `backoffLevel`).
- **Strategy knobs** (settings JSON, `src/lib/db/repos/settingsRepo.js`): global `fallbackStrategy` (`fill-first`|`round-robin`), `stickyRoundRobinLimit` (3), per-provider `providerStrategies[provider]` overrides, `comboStrategy`, `comboStrategies[name]`, `comboStickyRoundRobinLimit`.
- **Client API keys** (`apiKeys` table; `src/lib/db/repos/apiKeysRepo.js`; routes `src/app/api/keys`): format `sk-{machineId}-{keyId}-{crc8}` (`src/shared/utils/apiKey.js::generateApiKeyWithMachine`; legacy `sk-{random8}`) — the machineId is embedded in the key (derived via `node-machine-id`, `src/shared/utils/machineId.js`). Stored in plaintext (`key TEXT UNIQUE`). Fields: `name`, `machineId`, `isActive`, `accessRestricted`, `accessAllow`.
- **Per-key access control** (`src/sse/services/keyAccess.js`, `src/shared/constants/keyAccess.js`, `src/shared/utils/keyAccess.js`): unrestricted by default, or restricted to an exact allow-list of combo names and resolved `providerId/model` pairs (alias spellings canonicalised; combo grants its members only via the combo; checked before any credential lookup; key read from Bearer, `x-api-key`, `x-goog-api-key`, `?key=`). **No wildcards, no deny list, no per-key rate limit, no per-key quota/budget, no per-key expiry.** Unknown key ⇒ treated as unrestricted when `requireApiKey` is off.
- **Dashboard auth** (`src/dashboardGuard.js`, `src/lib/auth/*`): JWT session cookie (`JWT_SECRET`), `INITIAL_PASSWORD` default `123456` (!), OIDC/SAML (`src/app/api/auth/{oidc,saml}`), CLI token header `x-9r-cli-token` (derived from machine id), trusted-peer headers (`src/lib/auth/trustedPeer.js`). Public prefixes `/v1*` rely on API-key auth only.
- **Token-sharing rules**: nothing is enforced in code beyond isolation of accounts per connection. Provider ToS risk is only surfaced as UI notices (`deprecationNotice: "RISK_NOTICE"` in `registry/codex.js`). Shared pool = all clients with any valid key (or no key) draw from all connections; restriction only through key allow-lists of combos/models. No per-user ownership of connections. Refresh-token rotation sharing is handled by "adopt newest DB refresh token" (see §2).
- **Local MITM** (`src/mitm/`: `server.js`, `manager.js`, `cert/`, `dns/`, handlers `antigravity`, `copilot`, `cursor`, `kiro`): intercepts IDE traffic via DNS override + self-signed CA (`node-forge`) to reroute Antigravity/Copilot/Cursor/Kiro IDE calls through 9router; requires elevation (`winElevated.js`).

---
## 6. Usage tracking / KPIs / logging / cost

- **Write path**: `src/lib/db/repos/usageRepo.js::saveRequestUsage(entry)` (called from stream `onStreamComplete` / non-stream handler in `open-sse/handlers/chatCore/*`). Computes `cost` via `calculateCost(provider, model, tokens)` → `open-sse/providers/pricing.js::calculateCostFromTokens` using prices in `pricingRepo.js` (user-editable, `src/app/api/pricing`). Cost is *notional* (README: "for tracking/comparison only; 9Router never charges").
- **Tables**: `usageHistory` (row per request: timestamp, provider, model, connectionId, **apiKey (raw key string)**, endpoint, promptTokens, completionTokens, cost, status, `tokens` JSON incl. cached/reasoning, `meta`); `usageDaily` (`dateKey` PK → JSON aggregates with `byApiKey` keyed `"<apiKey>|<model>|<provider>"`, by provider/model/connection); `requestDetails` (`src/lib/db/repos/requestDetailsRepo.js`, `chatCore/requestDetail.js`: full request/response payload capture, indexed by ts/provider/model/conn; toggled in settings). RAM ring (`RING_CAP`) + `global._statsEmitter` for live stream (`statsEmitter`); `trackPendingRequest/getActiveRequests` for in-flight view.
- **Granularity**: per request; aggregated per day × {provider, model, connection/account, API key}. Not per end-user/session/client app beyond API key.
- **Queries**: `getUsageStats(period)` (byProvider, byModel, byAccount, byApiKey with masked key + key name), `getChartData(period "7d"…)`, `getUsageHistory(filter)`, `getRecentLogs`. Routes `src/app/api/usage/*`; dashboard pages under `src/app/(dashboard)/dashboard/usage` (recharts). Legacy `src/lib/usageDb.js` & `usageRepo.js` shim (CLAUDE.md notes usage.json/log.txt still live under `~/.9router` irrespective of `DATA_DIR`).
- **Provider-side quota display**: `open-sse/services/usage.js` + `usage/` fetch real quota from providers (Codex wham/usage, Antigravity, Claude, GitHub Copilot, minimax-code…), displayed per account; `src/sse/services/antigravityQuota.js` feeds routing.
- **Logging**: `src/sse/utils/logger.js` (masked keys, `▶` unified request line with format/thinking/account), `open-sse/utils/debugLog.js`, `src/lib/consoleLogBuffer.js` (dashboard console view), request logs `reqLogger` threaded through stream transforms.
- Caveats: raw API key stored in usage rows (only masked on read); `usageDaily` stored as JSON blobs; no retention/rotation policy seen for `usageHistory`/`requestDetails` beyond ring caps; no alerting/budget enforcement.

---
## 7. Extra features — core vs. bloat for a lean router

| Feature | Where | Verdict |
|---|---|---|
| OpenAI-compatible `/v1/chat/completions`, `/v1/models` | `src/app/api/v1/*` | **core** |
| Anthropic `/v1/messages` + Responses + Gemini inbound | `translator/`, `v1/messages`, `v1beta` | **core** (at least openai+anthropic) |
| Request/response translators w/ OpenAI pivot | `open-sse/translator/` | **core** |
| Combos w/ fallback + round-robin | `open-sse/services/combo.js` | **core** |
| Multi-account fallback w/ per-model cooldown | `accountFallback.js`, `auth.js` | **core** |
| OAuth PKCE/device flows + background refresh | `src/lib/oauth/`, `backgroundTokenRefresh.js` | **core** (for subscription routing) |
| Client API keys + per-key allow-list | `apiKeysRepo.js`, `keyAccess.js` | **core** |
| Usage/cost tracking (per key/model/account) | `usageRepo.js`, `pricing.js` | **core** |
| Per-connection proxy / proxy pools | `src/lib/network/`, `proxyPoolsRepo.js` | useful, optional |
| Empty-response peek/failover | `combo.js`, `emptyFailover.js` | useful (small) |
| Capability auto-switch (vision/pdf) / capacityAdapter | `combo.js`, `services/capacityAdapter.js` | useful, optional |
| RTK token saver (tool_result compression, fail-open): filters git-diff/log/status, grep, ls, tree, find, dedupLog, smartTruncate | `open-sse/rtk/*` | optional; keep only if token cost matters — **bloat** by default |
| Caveman / Ponytail prompt-injection (terse-output system prompts), custom prompt, `systemInject.js` | `open-sse/rtk/{caveman,ponytail,customPrompt,systemInject}.js` | **unnecessary bloat** |
| Headroom (external compression sidecar) / pxpipe | `src/lib/headroom`, `src/lib/pxpipe`, `rtk/{headroom,pxpipe}.js`, docker-compose `headroom` | **unnecessary bloat** |
| Smart combo (LLM router) / fusion (panel+judge) | `combo.js`, `systemoneRouter.js` | **unnecessary bloat** for lean router |
| "systemone" router | `open-sse/handlers/systemoneCore.js`, `services/systemoneRouter.js` | **bloat** |
| Web-cookie scrapers (chatgpt-web, gemini-web, grok-web, deepseek-web + PoW, perplexity-web, muse, uc, veoaifree), browserPool/virtualDisplay/playwright/wreq | `open-sse/executors/*-web*`, `services/{browserPool,obscura,virtualDisplay,lazyRuntime}.js` | **unnecessary bloat** (+ ToS/legal risk, heavy) |
| Client cloaking / fingerprint spoofing | `utils/claudeCloaking.js`, `opencodeFingerprint.js`, `claudeCliVersion.js` | **bloat / risk** (ToS) |
| Cursor/Kiro/Windsurf/Zed/Qoder/Trae/CodeBuddy/CommandCode custom binary protocols | executors + `utils/cursorProtobuf.js`, `awsEventStream.js` | per-provider; **bloat** unless needed |
| TTS/STT/image/video/embedding/search/fetch handlers | `open-sse/handlers/*Core.js`, `v1/{audio,images,videos,embeddings,search,web}` | **bloat** for a chat router (embeddings maybe core) |
| MITM proxy for IDEs | `src/mitm/` | **bloat** |
| Tunnels (Cloudflare `cloudflared`, Tailscale) | `src/lib/tunnel/`, `src/app/api/tunnel/*` | **bloat** (use external tooling) |
| MCP bridge (stdio↔SSE) | `src/lib/mcp/stdioSseBridge.js`, `src/app/api/mcp/[plugin]/{message,sse}` | **bloat** |
| CLI-tool config writers (Claude/Droid/Cowork/Hermes/etc. settings) | `src/app/api/cli-tools/*`, dashboard `cli-tools/` | convenience; **bloat** |
| i18n (many locales) | `i18n/`, `src/i18n`, `public/i18n/literals/*.json` | **bloat** |
| Dashboard (Next.js, Monaco, flow editor) | `src/app/(dashboard)` | optional UI; a lean router needs only a small admin API |
| OIDC/SAML dashboard login | `src/app/api/auth/{oidc,saml}` | **bloat** |
| Auto-updater, tray, appUpdater | `src/lib/{appUpdater,updater}`, `cli/` | **bloat** |
| Cloud sync (see §8) | README, `docs/ARCHITECTURE.md` | **bloat** / not present in this tree |
| Skills (agent docs) | `skills/`, `gitbook/` | n/a |
| SSRF guard | `src/shared/utils/ssrfGuard.js` | **core** if user-defined provider URLs exist |
| DB backup/migrations | `src/lib/db/backup.js`, `migrate.js` | **core-ish** |

---
## 8. Desktop / multi-machine story

- Primary mode: **single-machine local gateway** (npm CLI `9router` or Docker) with tray launcher (`cli/`). Not a desktop (Electron/Tauri) app in this repo — "desktop" = CLI launcher + tray + browser dashboard.
- Remote access: Cloudflare/Tailscale tunnels (`src/lib/tunnel/`, `src/app/api/tunnel/*`), or run on VPS/Docker with `HOSTNAME=0.0.0.0`; `dashboardGuard.js` forces auth for non-local access; `custom-server.js` hardens client-IP detection.
- **Machine identity**: `node-machine-id` → `getConsistentMachineId(salt)` (`src/shared/utils/machineId.js`, `open-sse/shared/machineId.js`, salt `MACHINE_ID_SALT`). Embedded in client API keys (`sk-<machineId>-…`) — the design hint of a cloud service that could map a key back to a machine, i.e. keys are machine-scoped, not user-scoped.
- **Central server sync of keys**: README advertises "Cloud Sync — sync providers, combos and settings across devices … secure encrypted storage" with env `CLOUD_URL`/`BASE_URL` (README ~L660-690) and `docs/ARCHITECTURE.md` lists `src/app/api/sync/*`, `cloudSyncScheduler.js`. **None of that code exists in this checkout** (no `src/app/api/sync`, no `src/app/api/cloud`; `tests/unit/embeddings.cloud.test.js` imports a `cloud/` Cloudflare Worker dir that's absent — per `CLAUDE.md`). So: documented but not shipped here; the hosted cloud endpoint is a closed/external service. There is no multi-machine pooling of keys/accounts in-repo; each machine has its own SQLite. Moving state = copy `DATA_DIR`/`db` (backup endpoints `src/app/api/settings/database`, ALWAYS_PROTECTED).
- Implication: if a cloud sync did exist, it would ship OAuth refresh tokens (plaintext in DB) to a third party — treat as a security risk.

---
## 9. License & commercial usability

- `LICENSE`: **MIT** — "Copyright (c) 2024-2026 decolua and contributors"; `cli/LICENSE` also present. Permits commercial use, modification, redistribution, with copyright notice retained; AS-IS, no warranty.
- Notes:
  - Code license is clean for reuse/copying of architecture and code, but retain notice if copying files.
  - **Operational/legal risk is not in the license but in the behaviour**: impersonating official clients (Claude Code, Codex CLI, Copilot, Antigravity, Cursor, Kiro) with subscription OAuth tokens, cookie-scraping web chats (ChatGPT/Gemini/Grok/DeepSeek/Perplexity), PoW solving, MITM of IDEs, bypassing free-tier limits via proxy pools. These likely violate upstream ToS (registry marks Codex `deprecationNotice: "RISK_NOTICE"`); selling access or reselling shared subscription tokens commercially is high risk. Safe commercial subset: API-key providers (OpenAI, Anthropic, Gemini, OpenRouter, etc.) the user owns.
  - Embedded third-party constants (OAuth client IDs of official CLIs in `src/lib/oauth/constants/oauth.js`, `open-sse/config/codexInstructions.js`, `grokCli.js`) are other parties' identifiers/prompts — not covered by MIT's grant from the repo author.
  - Optional dep `@aws-sdk/*`, Monaco, etc. are separately licensed (permissive); `node-forge` is BSD/GPL dual (BSD chosen).
  - Dashboard default password `123456` and plaintext tokens/keys → don't deploy as multi-tenant SaaS without rework.

---
## 10. Strengths to copy / weaknesses to avoid (for a lean router on the pi-ai protocol)

### Strengths to copy
- **OpenAI-pivot translator registry** with exact-pair "direct routes" and self-registration (`open-sse/translator/index.js`) — but in a lean router, pi-ai's unified message/stream-event model can *be* the pivot (one canonical `Context`/`AssistantMessageEvent` type) and each provider only needs `toProvider(context)` and `fromProviderStream(events)`; inbound adapters (`/v1/chat/completions`, `/v1/messages`, `/v1/responses`) map to/from the pi-ai canonical form.
- **Declarative provider registry** (one file per provider: id, alias, baseUrl, format, headers, models, thinking options, pricing, usage URL) + one generic OpenAI-compatible executor; only write bespoke executors for non-OpenAI protocols (`open-sse/providers/registry/*`, `executors/default.js`).
- **Per-(account, model) cooldown locks** instead of per-account (`modelLock_<model>`): a 429 on one model does not benefit-lock the rest (`accountFallback.js`). Copy the idea, but store as a proper table `(connection_id, model, locked_until)`.
- **Error classification as data** (`ERROR_RULES` table: provider, text|status → cooldown|backoff) and the **credential-fault vs request-fault distinction** (`requestScoped`): validation/context-overflow 4xx must not cool a healthy account, and combos should still advance.
- **Exponential backoff with persisted level** + **honouring provider-reported reset times** (Codex `resets_at`, Antigravity quota API, Copilot monthly) overriding the heuristic.
- **Empty-2xx detection** by peeking the stream before committing a combo member (`peekComboResponse`).
- **Refresh-token rotation safety**: re-read DB before refreshing and adopt newer token; dedup concurrent refreshes (`tokenRefresh/dedup.js`); background proactive refresh with lead time (`backgroundTokenRefresh.js`).
- **Per-key allow-list on resolved identities** (alias-canonicalised, checked before credential lookup — `keyAccess.js`).
- **Fail-open request mutators** (RTK pattern: any error returns untouched body) — good discipline for optional transforms.
- **SQLite with WAL + adapter fallback** and additive schema sync (`schema.js` + `migrate.js`), automatic pre-migration backup.
- Usage records carrying provider/model/connection/apiKey/endpoint/tokens/cost with daily rollups for cheap dashboards (`usageRepo.js`).
- Capability-aware routing (vision/pdf/tools detection → reorder members) (`combo.js::detectRequiredCapabilities`).

### Weaknesses to avoid
- **Giant surface area**: ~130 providers, TTS/STT/image/video/search, web scrapers, MITM, tunnels, MCP, i18n, auto-updater, Next.js dashboard with Monaco — huge dependency/attack surface for a router. Keep a small core (chat, models, embeddings at most).
- **Selection state race/scale**: single global in-process promise mutex + read-modify-write JSON blobs. Use atomic SQL (`UPDATE … RETURNING` / `BEGIN IMMEDIATE`) or in-memory state owned by one process with write-behind; track **in-flight counts** and decrement on completion; use a per-provider (not global) lock.
- **Non-persistent / unbounded in-memory stickiness** (`comboRotationState`, sticky smart sessions, Antigravity quota cache): either persist with TTL or accept loss explicitly; add LRU/TTL on per-session maps.
- **"Current account" derived from lastUsedAt** is fragile (test calls, pins steal it). Store an explicit pointer/cursor per provider, or use a deterministic hash for session affinity (consistent hashing of session id → connection) so stickiness is stateless and restart-proof.
- **Heuristic text-match 429 detection**; no use of `Retry-After` / `x-ratelimit-reset-*` headers in the generic path. Parse headers first, then status, then body text; cap cooldown by the provider's declared reset (don't cap at 30 min).
- **Treating 401/402/403/404 uniformly as 2-min cooldown**: distinguish auth (try refresh → retry once → disable on invalid_grant), billing/quota (long lock until reset), model-not-found (model-scoped permanent-ish lock).
- **Flat dynamic keys in JSON blobs** for locks, backoff, usage; untyped, unindexable, no retention. Use normalised tables and retention policies (`usageHistory`/`requestDetails` growth is unbounded).
- **Plaintext secrets**: tokens in SQLite JSON; client keys stored raw and written raw into `usageHistory.apiKey`; default dashboard password `123456`; machineId embedded in key. Store hashed client keys (show once), encrypt provider tokens (OS keychain / envelope key), log key *ids* not keys.
- **Auth off by default** on `/v1` (`requireApiKey` false) — default-deny for non-loopback.
- **No per-key rate limits/budgets/expiry**, no per-account budget; only allow-lists. A lean router for teams should add RPM/TPM and $ caps per key, enforced in the same SQL path as selection.
- **Stale docs vs code** (`docs/ARCHITECTURE.md` describes removed `db.json` and cloud sync) and README advertising features (Cloud Sync) absent from the repo.
- **Combo loop re-tries known-locked members every request** and uses `backoffLevel=0`; instead consult account availability first and skip members with zero available accounts without issuing a request.
- **ToS-risky impersonation features** (cloaking, cookie scrapers, MITM) — exclude from a commercially usable router; support only official API-key and documented OAuth (e.g. device flows sanctioned by the vendor).
- **Mid-stream failover absent** — decide up-front: buffer first N tokens/peek and switch if empty; after commit, surface error in-protocol (Anthropic `error` event / OpenAI chunk with `finish_reason:error`).
- **Testing hygiene**: ~64 failing tests accepted as baseline (`tests/__baseline__/`), implying regressions are judged by diff rather than green CI.

### Suggested lean design sketch (pi-ai template)
1. Inbound adapters (OpenAI chat, Anthropic messages, optionally Responses) → pi-ai `Context` + options; outbound pi-ai event stream → adapter-specific SSE.
2. `providers` table = registry file(s) + connections table `(id, provider, auth_type, secret_enc, priority, weight, enabled, proxy)`.
3. `cooldowns(connection_id, model, until, level, reason)` table + in-memory cache; selector = filter(not cooled, key-allowed, capability) → strategy (priority | round-robin | session-hash sticky | least-in-flight) → atomic claim.
4. Error classifier = data table (header → status → body regex) producing `{scope: account|model|request, cooldown, resetAt}`.
5. Token manager: single-flight refresh per connection, DB-newer-token adoption, background lead refresh.
6. Usage: append-only `usage(ts, key_id, connection_id, provider, model, in, out, cache, cost, status, latency)` + daily rollup; hashed keys.
