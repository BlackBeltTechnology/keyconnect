# KeyConnect: project description

KeyConnect is a lean key router. It pools API keys and OAuth subscription accounts
behind one endpoint that speaks **pi's own protocol** (`pi-messages`), plus
OpenAI Chat Completions and Anthropic Messages, and fans out to **every provider pi-ai
supports**.

Sources distilled (full notes in `docs/research/`):

| Source | File | What we took | What we threw away |
|---|---|---|---|
| pi-ai (MIT) | `docs/research/pi-ai.md` | The protocol, **all provider adapters as a dependency**, OAuth flows, cross-provider handoff rules, `Usage`/cost model | nothing: it *is* the engine |
| 9router (MIT) | `docs/research/9router.md` | Per-(account, model) cooldowns, error-rules-as-data, request-scoped vs. credential-scoped faults, refresh-token rotation safety, background refresh, empty-response peek | 130 hand-written translators, web scrapers, MITM, cloaking, tunnels, i18n, Next.js, RTK/caveman prompt injection, fusion/smart routing, `lastUsedAt`-derived stickiness, plaintext secrets, auth-off-by-default |
| LiteLLM (MIT + commercial `enterprise/`) | `docs/research/litellm.md` | Session/deployment affinity design (TTL pins, re-pin on failover), budget/rate-limit schema shape, Prometheus metric vocabulary, Grafana dashboard layout | Everything as a dependency (Python, Postgres+Prisma+Redis, 23k-line proxy, license gates) |
| Similar projects | `docs/research/similar.md` | sub2api/CRS sticky sessions + carpool share rules, claude-code-hub fail-open + async writes, OpenRouter cache-aware stickiness, Mirrowel "log in locally then push to server", Bifrost/Envoy metric naming | AGPL/GPL/LGPL code (ideas only) |

---

## 1. Principles ("no unnecessary features")

1. **pi is the template.** The internal currency is pi-ai's `Context` / `Message` /
   `AssistantMessageEvent` / `Usage`. Every inbound dialect is an adapter onto it, and every
   upstream is reached through `@earendil-works/pi-ai`'s `Provider.streamSimple()`. We write
   **zero** provider translators. When pi-ai adds a provider, KeyConnect gets it with a version bump.
2. **One process, one SQLite file, one runtime dependency.** Node ≥ 24 (`node:sqlite`, native TS
   type stripping), `@earendil-works/pi-ai`. No framework, no ORM, no Redis.
3. **Selection is synchronous.** `node:sqlite` is synchronous, and the selector never `await`s
   between reading state and claiming an account. So Node's single thread *is* the lock.
   9router needed a global promise mutex and still raced, and we need neither.
4. **Secure by default.** Client keys are stored as SHA-256 hashes (shown once). Upstream secrets
   are AES-256-GCM encrypted at rest. Auth is required on every route. Usage rows carry key
   *ids* and never raw keys. Upstream auth never falls back to the server's ambient env.
5. **Chat only.** No TTS/STT/image/video/search/embeddings in v0.1 (pi-ai has image models. Add
   later only if asked).

## 2. Topology

```
 desktop (owner of a Claude Max / Codex / Copilot sub)         central KeyConnect server
 ┌──────────────────────────────────────┐   HTTPS   ┌───────────────────────────────────────────┐
 │ keyconnect login anthropic --push     │──────────▶│ /v1/me/accounts   (encrypted at rest)       │
 │   (pi-ai OAuth in the local browser)  │           │                                            │
 │ keyconnect watch                      │◀──SSE─────│ /v1/events        (key/account notifications)│
 │   (OS notifications, models.json sync)│           │                                            │
 │ pi  ──models.json "keyconnect"───────▶│──────────▶│ /pi/messages      (pi-messages, lossless)   │
 │ Claude Code / Codex / any OpenAI SDK ─│──────────▶│ /v1/messages, /v1/chat/completions          │
 └──────────────────────────────────────┘           │        │ selector (sticky, share rules)    │
                                                    │        ▼                                    │
                                                    │ pi-ai Provider.streamSimple(account auth)   │──▶ 43 providers
                                                    │ /metrics ──▶ Prometheus ──▶ Grafana          │
                                                    └───────────────────────────────────────────┘
```

## 3. Data model (SQLite, `src/db.ts`)

| table | purpose |
|---|---|
| `users(id, name, role, created_at)` | humans; `role` = `admin` or `member` |
| `client_keys(id, user_id, name, key_hash, prefix, limits_json, expires_at, revoked_at, last_used_at)` | what clients present. Limits: `windowUsd`, `dailyUsd`, `maxConcurrent`, `models[]` (glob) |
| `accounts(id, provider, label, owner_user_id, auth_type, secret_enc, identity, priority, max_concurrent, share_json, status, status_reason, expires_at)` | upstream credentials. `identity` = OAuth subject/email (KPI binding). `status` = `active`, `needs_reauth` or `disabled` |
| `cooldowns(account_id, model, until, level, reason)` | per (account, model). `model='*'` locks the whole account |
| `pins(affinity_key, provider, model, account_id, expires_at, last_used_at)` | sticky sessions, sliding TTL |
| `responses(response_id, account_id, provider, api, model, created_at)` | signature provenance for history re-tagging |
| `usage(ts, key_id, user_id, account_id, provider, model, dialect, input, output, cache_read, cache_write, reasoning, cost_usd, status, latency_ms, ttft_ms, sticky, error_class)` | append-only, the source of every KPI |
| `aliases(alias, targets_json)` | `cc/sonnet` → ordered fallback list of `provider/model` |

## 4. Routing: sticky round robin done right

9router's "sticky" is "keep using whoever has the newest `lastUsedAt` for N requests". Any test
call or pin steals it, it is not in-flight aware, combo state is lost on restart, and the cursor is
global rather than per conversation. KeyConnect pins **conversations**, not counters.

**Affinity key**, first hit wins:
1. pi `options.sessionId`, headers `x-session-id`, `session_id`, `x-client-request-id`, `x-session-affinity`
2. OpenAI `prompt_cache_key` / `user`, Anthropic `metadata.user_id`
3. Derived: `sha256(keyId + model + systemPrompt + firstUserMessage)`. This is stable for the
   whole conversation and needs no client cooperation.

**Selection** (`src/router/selector.ts`, synchronous):
```
candidates = accounts(provider) where status=active
             ∧ no cooldown(account, model|*) in force
             ∧ inflight(account) < max_concurrent
             ∧ shareRule(account, caller) allows       (§5)
if pin(affinityKey) ∈ candidates → use it                       (sticky_hit)
else pick min by (inflight, windowUtilisation, priority, lastUsed)  (sticky_miss / sticky_break{reason})
     upsert pin(affinityKey → account, ttl)                    (sliding, default 1h = prompt-cache life)
inflight(account)++   // decremented in finally{} when the stream ends
```
A pin is **only** broken when its account becomes ineligible (cooldown, reauth, share limit,
concurrency). The reason goes to `keyconnect_sticky_break_total{reason}`, because every break
is a lost prompt cache and worth watching.

**Failover**: before the first content event reaches the client, an upstream error is invisible.
We hold `start`, classify the error, cool down, and retry on the next candidate (max 3 accounts,
then the next alias target). After content has flowed we surface the error in-protocol.

**Error classification** (`src/router/errors.ts`) works on HTTP status + headers captured
through pi-ai's `onResponse` hook, then on the error message text:

| class | trigger | effect |
|---|---|---|
| `auth` | 401, 403 + "invalid/expired/revoked token" | OAuth: force refresh once, else `needs_reauth` + notify owner. API key: disable + notify |
| `quota` | 429, 402, "quota", "rate limit", "usage limit" | cooldown (account, model) until `retry-after` / `*-reset` header, else exponential 5 s → 30 min. Codex/Claude window resets are honoured **uncapped** |
| `overloaded` | 529, 503, "overloaded" | 15 s model-scoped cooldown, failover |
| `transient` | other 5xx, network | 10 s cooldown, failover |
| `request` | 400/404/413/422, pi `isContextOverflow()` | **no** cooldown, **no** failover. It is the caller's fault and is returned as is |
| `aborted` | client went away | nothing |

## 5. Rules on token sharing from shared accounts

Every account has an owner. The currency is **cost-equivalent USD at list price** (pi-ai's
`usage.cost.total`), so Opus is automatically more expensive than Haiku against the same
budget. This is new-api's "model ratio" for free.

`accounts.share_json`:
```json
{ "mode": "pool",            // "private" = owner only | "pool" = everyone allowed
  "windowHours": 5,          // matches Claude/Codex rolling windows
  "windowUsd": 40,           // the account's capacity per window (cost-equivalent);
                              //   learned automatically from the spend at the first quota 429
  "reservePct": 20,          // the last 20% of the window is owner-only
  "guestMaxConcurrent": 2,
  "allowUsers": [] }         // optional allow-list (empty = everyone)
```
Rules, applied in the selector:
1. **Private accounts** serve only their owner.
2. **Owner reserve**: once window utilisation ≥ `100 - reservePct` %, guests are excluded from that
   account (owner priority, the sub2api "carpool" rule).
3. **Guest concurrency cap** per account, so one guest cannot starve the owner's interactive session.
4. **Per-key caps** (`client_keys.limits`): `windowUsd` (rolling), `dailyUsd`, `maxConcurrent`,
   `models` globs. Exceeding a cap returns 429 with `retry-after`.
5. **Fairness**: among eligible accounts, a guest is steered to the account with the lowest window
   utilisation, which spreads load and leaves owners headroom.
6. **Learned capacity**: when an account hits a `quota` error, the spend observed in its window is
   recorded as `windowUsd` if none was configured. This replaces guessing.

Note: sharing a consumer subscription across people may violate the provider's ToS.
KeyConnect makes this the operator's explicit choice (`mode: "private"` is the default).

## 6. Key update: local notification

The server has an in-process event bus (`src/events.ts`). Events:
`account.refreshed`, `account.refresh_failed`, `account.needs_reauth`, `account.cooldown`,
`account.restored`, `account.capacity_learned`, `key.created`, `key.rotated`, `key.revoked`,
`quota.threshold` (80% / 95% of a window).

* `GET /admin/events` (admin, everything) and `GET /v1/events` (a client key sees only its own
  user's keys and accounts) as SSE with `Last-Event-ID` replay from a 500-event ring.
* `keyconnect watch` (the desktop side) subscribes and raises **OS-native notifications**
  (`osascript` on macOS, `notify-send` on Linux, a PowerShell toast on Windows). On `key.rotated`
  it rewrites the `keyconnect` provider in `~/.pi/agent/models.json` in place, so pi picks up the new key on its
  next `/model`. On `account.needs_reauth` it tells the owner to run `keyconnect login <provider> --push`.

## 7. Desktop ↔ central server for key management

* OAuth logins run **on the desktop** (`keyconnect login <provider>`) using pi-ai's own provider
  flows (PKCE callback server or device code). The browser, IP and fingerprint stay the owner's.
  The resulting credential is POSTed over TLS to `/v1/me/accounts` and encrypted at rest.
* The server owns refresh: single-flight per account, with a re-read before refresh (refresh tokens
  rotate, and reusing an old one revokes the session) and a background sweep every 5 min for
  tokens expiring within 30 min.
* `keyconnect connect --server URL --key KEY` writes the `keyconnect` provider into
  `~/.pi/agent/models.json` with `api: "pi-messages"` and the live model list from `/v1/models`. Your pi
  role presets then point at `keyconnect/<provider>/<model>` (see README, "Proxy preset").

## 8. KPIs bound to account identity

Every `usage` row carries `account_id`, and every account carries `identity` (the OAuth subject:
the email from the JWT, `chatgpt_account_id`, or a label). KPIs (`GET /admin/kpi`, `GET /v1/me/kpi`):

* per account/identity: requests, tokens in/out/cache, cost-equivalent USD, window utilisation
  %, 429 rate, cooldown seconds, sticky hit-rate, "subscription value"
  (cost-equivalent USD per window, the "what did my $200 Max plan actually buy" number)
* per user/key: spend vs. caps, models used, latency p50/p95, TTFT
* per model/provider: error classes, failover count

**OAuth login of humans** to the KPI view (OIDC: GitHub/Google) is roadmap. In v0.1 humans
authenticate with their client key and admins with the admin token. KPIs are already
keyed by the OAuth account identity, so adding OIDC only changes *who may look*, not the data.

## 9. Grafana

`GET /metrics` (Prometheus text format, hand-rolled, no dependency). Labels stay low-cardinality:
`provider, model, account (id), user (id), dialect, class`.

```
keyconnect_requests_total{provider,model,account,user,dialect,status}
keyconnect_tokens_total{provider,model,account,user,type=input|output|cache_read|cache_write|reasoning}
keyconnect_cost_usd_total{provider,model,account,user}
keyconnect_request_duration_seconds_bucket{provider,model,le}
keyconnect_ttft_seconds_bucket{provider,model,le}
keyconnect_errors_total{provider,account,class}
keyconnect_failovers_total{provider,from_account,class}
keyconnect_sticky_total{result=hit|miss|break,reason}
keyconnect_inflight{account}
keyconnect_account_window_utilisation_ratio{account,provider,identity_hash}
keyconnect_account_cooldown_seconds{account,model}
keyconnect_account_status{account,status}
keyconnect_key_window_spend_usd{key,user}
```
`ops/` has a `docker-compose.yml` (Prometheus + Grafana) with a provisioned dashboard covering
account utilisation, sticky hit rate, spend per user, failovers, latency/TTFT, and
reauth-needed alerts.

## 10. Protocol surface

| route | dialect | fidelity |
|---|---|---|
| `POST /pi/messages` | pi-messages (`{model, context, options}` → `PiMessagesEvent` SSE) | **lossless**: signatures, redacted thinking, tool ids, `responseModel`, usage/cost |
| `POST /v1/chat/completions` | OpenAI Chat (stream + non-stream, `reasoning_content`, tools, images, `stream_options.include_usage`) | LCD, aligned with pi's openai-completions mapping |
| `POST /v1/messages` | Anthropic Messages (stream + non-stream, thinking + signatures, tool_use, images) | rich. Signatures preserved when the upstream is Anthropic |
| `GET /v1/models` | OpenAI list | ids = `provider/model` + aliases |

**Signature provenance** (pi-ai §5 / §10.4): a pi client tags returned assistant messages with
*its* model (`provider: "keyconnect"`), which would make pi-ai drop every thinking signature on the
next turn. KeyConnect records `responseId → (account, provider, api, model)` and, on the next turn,
**re-tags** history messages to the real upstream identity, but only when the upstream about to be
called is the same model on the same account (or the provider is configured as signature-portable).
Otherwise pi-ai's `transformMessages` correctly drops foreign thinking. Sticky pins make "same
account" the normal case.

## 11. LiteLLM verdict (license + dependency)

* **SDK + proxy: MIT.** They are usable commercially, including inside subscription products.
* **`litellm/enterprise/**` is proprietary** (`LicenseRef-Proprietary`, per-seat, "forbidden to …
  distribute"). Gated behind `premium_user`: SSO > 5 users, audit logs, JWT/OAuth2 auth, org/team-admin
  hierarchy, key regeneration, `model_max_budget`, tag budgets, several guardrails, GCS/Azure log sinks,
  HashiCorp/GCP/CyberArk secret managers, `/spend/report`. **Not gated**: Prometheus, Grafana JSON,
  virtual keys, per-key/team budgets + TPM/RPM, router strategies, session affinity.
* **Trap**: `pip install "litellm[proxy]"` pins `litellm-enterprise`. Do not bake that into a shipped
  image without a license. License checks phone home to `license.litellm.ai`.
* **Decision: ideas only.** It is the wrong language (Python vs. our TS/pi stack), heavy to operate
  (Postgres + Prisma + Redis), and internals are churning (mid-migration to Rust). It speaks
  OpenAI-shaped events, so it would lose pi's signatures and tool-call deltas. We borrowed its affinity
  design, metric names and budget shape. Its `model_prices_and_context_window.json` is unnecessary because pi-ai ships costs.

## 12. Roadmap (deliberately not in v0.1)

OIDC login for humans · multi-instance (move pins/cooldowns to Postgres + advisory locks) ·
OpenAI Responses inbound · mid-stream failover with content replay · per-account egress proxy ·
admin web UI (Grafana + CLI cover v0.1).
