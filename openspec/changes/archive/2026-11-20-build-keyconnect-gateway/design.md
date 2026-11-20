# Design

> Planning decisions, reviewed in three doubt cycles (three fresh-context and three
> cross-model reviewers per cycle plus a security threat model; decisions in `reviews/`). Items that still need verification against the pinned
> LiteLLM image are spike tasks in `tasks.md`, each with the fallback it would trigger.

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

### D1. LiteLLM unmodified; one routing locus; fail closed
Official LiteLLM image by digest, no fork, no source patch. We add nothing that imports or enables
`litellm-enterprise` and use no licensed feature (the base image may ship the package). Our image is
`FROM` it plus the `keyconnect-plugin` wheel and config; everything else lives in `keyconnect-api`.
Facts below are from `docs/research/litellm-extension-points.md` (v1.109.1 image); items marked
*spike* are verified on the pinned digest before the dependent work starts.
- **One routing locus.** The KeyConnect routing strategy (`CustomRoutingStrategyBase`) chooses the
  deployment and applies everything that decides *which* account may serve: group isolation, the
  account's model allow-list, sharing on/off, the limit, gifts, the queue and the fair split. The
  proxy config can't name a strategy, so the plugin installs it with
  `router.set_custom_routing_strategy` on the proxy's router at startup: an internal touchpoint,
  accepted as the one documented exception to "public extension points only" and covered by a
  conformance test on every LiteLLM bump. A self-check runs at startup and after every router
  rebuild; the strategy also checks on every request that it is still installed and re-installs
  itself after a router rebuild. Only if that fails does the gateway answer 503 instead of falling
  back to LiteLLM's default routing. *Spike 2.1 (PASS):* the router core honours a Python strategy; fallback = one
  deployment per account and model with LiteLLM model-group routing plus pre-call rejection.
- **Hooks** (`CustomLogger` in `litellm_settings.callbacks`): `async_pre_call_hook` validates the
  request (dialect items, D2) and rejects; it never chooses accounts. `async_log_success_event`
  attributes usage and reads quota from `llm_provider-*` headers; `async_post_call_failure_hook`
  classifies failures (D7); `async_post_call_streaming_iterator_hook` guards output items (D2).
- **Shared state.** KeyConnect's live ledger (membership and sharing rules mirrored from Postgres,
  window usage, reservations, gifts and their reservations, cooldowns, pins, active sets, rolling
  7-day spend, tokens per percent, pace history) is in its own Redis (`redis-kc`, no eviction, AOF) with atomic operations. Gifts,
  queue, cooldowns and limits are also written to the KeyConnect Postgres database on every change
  and rehydrated at start; pins and reservations are ephemeral (reservations expire after 10
  minutes, are released on failure or disconnect, and a reaper clears leftovers). If `redis-kc` or
  `keyconnect-api` is unreachable, each replica uses its in-memory copy (refreshed every 30 s) and
  only the caller's own accounts serve. Never fail open across groups. The strategy reads only
  `redis-kc`; `/v1` never calls `keyconnect-api`. Reservations are made after the candidate account
  is chosen, in its unit, idempotent per request id. An account whose access token is past expiry is
  skipped and refreshed in the background (no refresh in the request path); a provider 401 triggers
  one refresh (at most one per account per minute), a 403 does not.
- **Pins, cooldowns and retries are KeyConnect's.** LiteLLM's affinity checks, cooldowns
  (`disable_cooldowns: true`), fallbacks and mid-stream fallback are off for KeyConnect model groups,
  so there is one source of truth. Conversation key: `previous_response_id`, Responses
  `prompt_cache_key`, `x-session-id`, Anthropic `metadata.user_id`, else a hash of the key and the
  first user message (`previous_response_id` only if KeyConnect routed it); pins live 1 hour. A
  pinned conversation keeps its account while it has any room for the caller (taper and limit don't
  move it until the hard limit or a cooldown); pins are re-validated on every turn (*spike:* what pi and
  Claude Code send). Retry: `num_retries: 1` before the first byte only if LiteLLM re-invokes the
  strategy with the failed account excluded (*spike*); otherwise no gateway retry and the next
  request routes elsewhere. KeyConnect refusals carry `x-keyconnect-origin: gateway` and never
  cool an account down; only upstream provider errors do.
- **LiteLLM features admins own** (aliases, fallbacks, guardrails, MCP, cache) are checked by the
  reconcile on KeyConnect model groups: content-modifying guardrails and any alias or fallback that
  crosses provider family (family = model id prefix) are disabled, logged, audited and alerted. The
  response cache cannot be turned off live through LiteLLM's API, so the plugin sends every
  KeyConnect request with `cache: {no-cache, no-store}` instead.
- **Accounts are deployments** written by `keyconnect-api` through `/model/new`, `/model/update`,
  `/model/delete` on the internal network, one wildcard deployment per account; its allowed model ids
  are kept by KeyConnect (shown as `kc_models`). Refresh writes only a changed `api_key`; `kc_*`
  fields change only with account state, never with usage, to avoid router churn.
  *Spike:* what `/model/update` resets and how fast it reaches every replica.
- **Claude subscriptions need no custom provider:** LiteLLM accepts `sk-ant-oat…` tokens and adds
  its OAuth beta header. KeyConnect adds no client identity, system prompt or headers (headers that
  LiteLLM's own provider code adds are fine); whatever Anthropic requires beyond that is the
  harness's job (pi, through its KeyConnect extension; early acceptance spike, see Risks).
  ChatGPT and Copilot tokens are injected as the deployment key (*spike*; fallback: an
  OpenAI-compatible deployment with headers, or `CustomLLM`). `CustomLLM` stays for providers LiteLLM
  lacks. Not used: LiteLLM's `claude_code` harness and its file-based token stores (ChatGPT
  authenticator, Copilot token exchange); `keyconnect-api` owns every token.
- **Keys and admins:** member API keys are LiteLLM team keys (team = group) with `kc_user`
  metadata; members are not LiteLLM users. Only `keyconnect-admin` users exist in LiteLLM, as
  `proxy_admin`, so LiteLLM's free SSO cap (5) covers them (*spike:* what the cap counts). Keys get a
  default 120 requests per minute and 8 parallel requests. Revocation blocks the key (`/key/block`) and
  invalidates LiteLLM's key cache; it stops working within 60 seconds on every replica. The key shows
  Revoked only after the block succeeded; `/key/delete` follows in the background with retries (it can
  take minutes under load), and the reconcile finishes deletes left over by restarts or outages. The plugin is
  installed with `--no-deps`; a hash check proves LiteLLM's files are unchanged. KeyConnect
  asks for an `sk-kc-` prefix if the pinned version accepts custom key values (*spike*).
- **No content in logs:** `store_prompts_in_spend_logs: false`, no body logging; no prompt,
  completion, token, key or master key in any log (log-scrubbing test). The master key is only in
  the `litellm` and `keyconnect-api` environments.

### D2. Pass-through messaging; users register `openai-responses`; no silent drops
The proxy never rewrites prompts or imitates a client, with one exception: Claude Code compat on
Claude subscription accounts (below). Users register KeyConnect as
**`openai-responses`** at `https://<server>/v1`, for every model. Reason, verified in LiteLLM
v1.109.1 source and pi-ai: LiteLLM's Responses bridge encodes Claude's signed `thinking_blocks`
into the reasoning item's `encrypted_content` and decodes them back in the original order on the
next turn (`litellm/responses/litellm_completion_transformation/reasoning_items.py`,
`transformation.py`); pi's `openai-responses` client sends `store: false` with
`include: ["reasoning.encrypted_content"]` and replays those items. So Claude's signatures survive,
OpenAI models are native, and the bridge carries reasoning for the others. Gemini, GLM, Kimi and
DeepSeek are proven per family by the conformance suite (D5), not assumed.
- **No silent drops.** LiteLLM runs with `drop_params: false` and `modify_params: false`; a
  checked-in list of Responses-only fields a target may ignore (`store`, `include`,
  `prompt_cache_key`, …) is handled explicitly (*spike:* pi's exact request shapes). Input:
  the pre-call hook checks every item and content type against a per-provider capability table
  (owned by the plugin, generated from the catalog plus a checked-in table, drift-tested) and
  rejects an unsupported one with HTTP 400 naming it. Output: the streaming iterator hook forwards
  items unchanged (the success hook does the same for non-streamed answers); an item that can't be
  represented in the client's dialect ends the answer with the dialect's error (Responses
  `response.failed`, Messages `error` event, Chat Completions a final `error` chunk), never an
  omission. Output-side drop tests gate releases.
- **Signatures:** no placeholder or fabricated signature is ever sent upstream. An unsigned block
  in a replay goes to the provider as-is and the provider's error comes back (LiteLLM error envelope,
  provider status and message kept).
- **Failover keeps signatures valid:** a conversation moves only to another account of the same
  provider serving the same model (the queue is model-conditional, D8), and retries happen only
  before the first byte reaches the client. If a provider rejects a signature from another account,
  the conversation fails with the provider's error, documented; nothing is stripped.
- **Exceptions:** tools that speak only Anthropic (Claude Code) use `/v1/messages`, native for
  Claude. Tools that speak only chat completions work, but Claude's thinking is not replayed; in a
  thinking + tool loop Anthropic then returns an error, which is passed through. The API access
  page recommends `openai-responses`.
<!-- claude-code-compat -->
- **Claude Code compat (amendment, live evidence).** On a Claude Max OAuth token Anthropic serves
  some models (e.g. `claude-haiku-5-5`) only to Claude Code: without the identity line "You are
  Claude Code, Anthropic's official CLI for Claude." as the first system block it answers 429
  `rate_limit_error` "Error" without `anthropic-ratelimit-unified-*` headers (Claude Code's headers
  alone do not help; `claude-haiku-4-5` works without it). So a detachable plugin module
  (`keyconnect_plugin/compat/claude_code.py`, deployment pre-call hook), **on by default**, applies
  to Claude subscription (OAuth `sk-ant-oat`) deployments only, never to Anthropic API-key or Z.ai
  ones: it inserts the identity line as a separate first system block (the client's system prompt
  follows unchanged; Messages, the Responses bridge, Chat Completions), adds `user-agent:
  claude-cli/<version> (external, cli)`, `x-app: cli` and the `claude-code-20250219` beta merged
  with LiteLLM's OAuth beta and the client's betas (no duplicates). It skips requests that already
  come from Claude Code (client user-agent `claude-cli/*`, or the identity block already first),
  and adds no `cache_control` (a constant prefix: the client's breakpoints keep caching it). Config
  `compat.claudeCode` in the git-managed config file (`enabled`, `identity`, `version` set by hand,
  no auto-versioning, optional additive `headers`), validated by keyconnect-api and mirrored to
  redis-kc, applied without reconnecting accounts. Admins can turn it off; the ToS/ban risk is
  recorded under Risks.
- **Per-model refusals.** A Claude subscription 429 whose unified headers are absent (or still say
  `allowed`) is Anthropic refusing one model, not window exhaustion: only that (account, model)
  cools down, briefly and capped; other models on the account keep routing. When every candidate
  refused, the client gets the provider's status and message in its dialect (secrets scrubbed),
  not `keyconnect_no_room`.
<!-- /claude-code-compat -->

### D3. Model catalog: models.dev hourly, registered into LiteLLM at runtime
- **Source:** `https://models.dev/api.json` (keyless; limits, prices, reasoning and effort levels,
  tools, modalities, release dates; verified 324 providers incl. Anthropic, OpenAI, Google,
  Copilot, Moonshot, Z.ai). Fallback: OpenRouter `/api/v1/models` (gap-filler only). Baseline: the
  map bundled in the pinned LiteLLM image.
- **Availability per account:** each account's own token asks the provider's model list which
  models it may use (hourly, jittered, ETag where supported); the result is the account's allow-list.
- **Validation:** max 50 MB, 30 s timeout, no off-host redirects; prices >= 0 (0 = free) and under
  $1000 per 1M tokens, context and max output at most 10M; compared with the last accepted copy, the
  whole copy is rejected if more than 10% of models disappear or more than 25% change price or
  context (the first copy needs a valid schema and at least 1000 models; an operator can accept the
  next copy once with `catalog.acceptNext` in git); a field that fails keeps its last good
  value; a price or context change over 50% for an existing model is applied and logged as a
  catalog event. Last good copy kept on any failure.
- **Merge:** models.dev wins for base price, context, max output and capability flags; LiteLLM-only
  fields (long-context tiers, cache prices) are kept; a base-price change on a tiered model keeps
  the tiers and is logged. Unknown model price: the highest-priced sibling of the same family,
  marked estimate.
- **Serving the map:** a one-shot `model-map-init` job copies
  `model_prices_and_context_window_backup.json` out of the pinned LiteLLM image into a volume keyed
  by the LiteLLM digest. `keyconnect-api` overlays the catalog on it and serves it at
  `LITELLM_MODEL_COST_MAP_URL`; LiteLLM starts only after `keyconnect-api` is healthy and refuses to
  start without the served map: the plugin asserts a `kc_map_version` sentinel entry at startup and
  raises if it is missing (no GitHub or bundled fallback). `keyconnect-api` health never depends on
  LiteLLM. LiteLLM runs one worker per container;
  `keyconnect-api` calls `/reload/model_cost_map` on every replica and checks each reports the new
  map version. *Spike:* reload is per process.
- **Model ids** are provider-prefixed (`anthropic/claude-sonnet-4-5`). A bare id maps to the
  prefixed one when exactly one provider family has it, else 404 listing the candidates. `GET /v1/models` and
  `GET /v1/models/{id}` are served by `keyconnect-api` (Caddy routes exactly those two paths there):
  it validates the key through LiteLLM `/key/info` (cached 15 s, busted on every replica through
  Redis pub/sub on revoke and group move) and lists the models the caller's
  group can reach, with context window, max output, prices, reasoning and input types (Anthropic
  shape when the request has `anthropic-version`). Only these `/v1` paths exist on the main host:
  `responses`, `chat/completions`, `messages` (to LiteLLM), `messages/count_tokens` and `models`;
  everything else is 404.
- **Unknown model** (routable, not yet in any source): works; context shown as unknown; its cost is
  the sibling estimate recorded in KeyConnect's request table.

### D4. Tools connect like any other provider
KeyConnect is one endpoint (`https://<server>/v1`) used with the user's own API key. Every tool adds
it the normal way as a custom provider: `openai-responses` where the tool supports it (pi, Codex,
OpenAI SDK), Anthropic base URL for Claude Code, chat completions only as a fallback (D2).
KeyConnect never finds, writes or updates tool config files (where each tool keeps its config
changes between versions, and silent edits are risky). The web client's **API access** page shows
the base URL, the user's API keys and copy-only snippets per tool. The server exposes the per-user
model list (`/v1/models`, served by `keyconnect-api`, D3) so
tools that read it stay current. Optional later: a small pi extension that refreshes pi's model
list live from that endpoint; not required.

### D5. Conformance suite gates every release
Exhaustive dialect types (convert, pass through, documented downgrade or explicit 400),
schema-coverage meta-test, golden fixtures recorded from real clients, multi-turn thinking + tool
tests driven by pi's own clients through the proxy for every family, output-drop tests, catalog
conversion tests, drift test (served `/v1/models` = LiteLLM's registered cost map), strategy and
hook installation checks, nightly direct-vs-proxy parity on structural invariants (item types,
order, signature presence), never content equality.
- **Credentials:** dedicated low-tier test accounts per provider in a protected CI environment
  (`conformance-live`) with a required reviewer; API-key accounts have a monthly spend cap. A
  spend-log contract test guards the LiteLLM tables KeyConnect reads. Pull requests run recorded fixtures; the live suite must pass
  before merge. A failing live test is retried twice; during a provider outage a maintainer may
  merge with a `provider-outage` label that is recorded in the release notes.

### D6. Subscription accounts
OAuth login for every subscription provider 9router supports (order: Claude Pro/Max, Google AI
Pro (Gemini), Kimi Coding; v1 covers the providers in the table below, each later 9router
provider is its own change), run by `keyconnect-api`; the desktop app only opens the
browser and returns the redirect (D15). Tokens are encrypted at rest. Provider definitions
(endpoints, client ids, headers, quota endpoint) are versioned data with a contract test each.

| Provider | Who signs in | What the deployment holds |
|---|---|---|
| Claude Pro/Max | keyconnect-api, OAuth + PKCE | access token `sk-ant-oat…` |
| ChatGPT / Codex | keyconnect-api, OAuth + PKCE | access token |
| Copilot | keyconnect-api, device code for GitHub, then Copilot token exchange | short-lived Copilot token |
| Gemini, Kimi | keyconnect-api, per provider definition | per definition |
| Z.ai GLM | pasted by the owner (Z.ai has no OAuth login) | the key |
| API-key accounts | pasted by the owner | the key |

- **Login safety:** S256 PKCE with the verifier held only by `keyconnect-api`; `state` bound to the
  user and the pending login, single use, 10 minutes, at most 3 pending per user; the server checks
  the returned loopback host and path. A busy provider port is reported ("Port N is in use by another
  program"), with device code offered where the provider has it. The provider account id is stored;
  a re-login must match it, and one provider account can be connected only once per deployment
  (checked only after the provider login, generic message, rate-limited and audited). The loopback
  listener binds 127.0.0.1 and ::1; `localhost`, `127.0.0.1` and `[::1]` are accepted.
- **Refresh:** when the access token reaches 80% of its lifetime, or on first use after expiry.
  Idle keep-alive refreshes keep the refresh token alive (interval = the smaller of the provider's
  minimum and 80% of the refresh token's lifetime); the minimum never blocks a needed refresh.
  Single flight with a blocking Postgres row lock per account (10 s timeout; the waiting worker
  re-reads and uses the new token); the new token pair is written to a pending row
  before use, and crash recovery tries the pending pair first.
- **Errors:** a rejected refresh (`invalid_grant`) means "needs login"; 5xx, 429 and network
  errors retry with backoff from 30 s to 15 min and the account stays active until the access token
  expires, then shows "refresh failing". A 401 first triggers one refresh and retry.
- **Disabled owner:** accounts pause, gifts on them end, keep-alive continues 30 days then stops.
- **Notifications** (independent triggers): refresh failing (3 failures and at least 15 minutes
  since the first, or the access token expired while refreshes fail; the account is then unroutable), expiring soon (known refresh-token expiry within 48 h), needs login (OS
  notification + one-click sign-in). A duplicate connection gets a generic "This account can't be
  connected here". An optional subscription fee (default from the provider definition) feeds
  "value this month".

### D7. Quota observation and cooldowns
Plan types: `subscription_window` (percent of each window), `subscription_requests` (Copilot:
percent of the monthly request allowance, model multipliers applied), `metered` and `prepaid`
(dollars per rolling 7 days against a weekly budget the owner sets), `rate_limited` and `unlimited` (no window;
also every account whose provider reports neither usage headers nor a usage endpoint). Snapshots
`{window, usedPct, resetAt, source}` come from response headers (passive) and provider usage
endpoints ported from 9router's fetchers (active).
- **Freshness:** a snapshot older than the smaller of 2 window lengths and 2 hours counts as
  unknown, and unknown closes the account to others ("Usage unknown, shared use paused"). Every
  request, the owner's too, first reserves its estimated cost (median of the
  caller's last 20 requests on that model, default 0.5% of the window) in the Redis ledger and
  settles it after the response, so parallel requests can't all pass the same gate; accepted
  overshoot is at most 2 percentage points. When room for only one more reservation is left, only the
  owner may take it.
- **Attribution:** per request, window percent is estimated from price-weighted tokens divided by
  the account's observed tokens per percent; estimates are reconciled to the header totals each
  window (clamped at 0, scaled down when over) and the difference is shown as "outside KeyConnect".
  Every request is recorded in KeyConnect's `request_events` table (90 days, group at request time).
- **Cooldowns:** a provider 429 with a reset time parks the account until that reset (clamped to 31
  days, longer values logged as anomalies); a 429 without a reset parks it 60 s, doubling to 15
  min; 5xx and timeouts back off from 30 s to 5 min. KeyConnect's own refusals never trigger a
  cooldown.

### D8. Sharing in plain words: a limit, gifts, leftovers, a queue
Explainer with simulations: `mockups/sharing/`. The UI says "tokens"; underneath it is the plan
type's unit (D7). Sharing is per account and off for a new account (limit = the group's default).
- **"Don't let others go over 60%."** With sharing on, others may use the account while the
  window's total usage (plus reservations) is below the limit. A fixed taper slows them from limit
  − 20 points to the limit (no owner control in v1); the taper applies to limit headroom only. The owner is never rejected by the gate and has
  priority over others.
- **"Give away what I won't use."** Optional per account. Near the reset, leftovers = what is left −
  the owner's maximum pace × hours left. Maximum pace = the 90th percentile of the owner's hourly
  usage rate (hourly buckets for windows up to 24 h, daily buckets for longer ones) over the last 4
  completed windows × (1 + margin, default 0.5); with fewer than 2
  completed windows nothing is released. Others may use `max(limit headroom, leftovers)`, so
  leftovers can use the owner's reserve near the reset; the UI says so.
- **Gifts: "Yes, 10% every week."** A gift is N% of every window of the account (5 h and weekly for
  Claude), labelled by the longest window. It lives inside the owner's limit, is reserved against the
  group pool until N% is used in that window, and still yields to the owner. In the last 10% of the
  window, the part the receiver won't use at their pace is released. "1 day" or "1 week" ends a
  gift at that time.
- **The queue.** Own accounts first (a new own account joins the end of that block), then gifts in
  approval order, the group's spare tokens last. The person can reorder freely; the spare stays
  last. KeyConnect uses the first item that serves the requested model and has room; inside the
  spare, the account with the most room. No account in the group serves the model → 404
  `keyconnect_model_not_available`; none has room → 429 `keyconnect_no_room` with `Retry-After` at the
  earliest reset, in the client's dialect.
- **Fair use of the pool:** each person active in the last 15 minutes gets at most an equal split of
  the live headroom; people using a gift don't count in the pool split.
- **Edge rules:** the limit can't go below the gifts given (rounded up to 5); "Yes" is disabled
  below 5% room; approvals are checked in one transaction; one open ask per person and account, at
  most 5 open asks per asker, no self-asks, a repeat after "No thanks" only after 24 h; asks to a
  disconnected account close.
- **Group bounds** (D17): highest limit (default 80%), default limit (60%), biggest gift (50%),
  leftover margin, ask expiry (7 days), lower highest limits per provider. A lowered bound clamps
  stored limits at the next sync; if gifts then exceed the limit, the newest shrink first; owners and
  receivers are notified and the clamp is audited. No cross-group sharing (D11).
- **Dollar-plan gifts** are dollars per rolling 7 days ("every week"), reserved and released on the
  rolling spend; the answer slider's maximum is min(biggest gift, limit − gifts given).
- **Plan types:** `rate_limited` and `unlimited` accounts have sharing on/off only (no limit, no
  gifts); the pool is shared by concurrency with one parallel slot held for the owner. On dollar
  plans, others are served while total spend (owner included) is below limit% of the weekly budget;
  asks and gifts are in dollars per week.

### D9. Model insight (Artificial Analysis)
`keyconnect-api` fetches `GET /api/v2/language/models` once a day with one shared free key
(100 requests/24 h; intelligence index, median speed/TTFT, prices), caches it, maps AA ids to our
model ids (unmatched flagged, never guessed). The metrics tabs show it in the Performance tab next to each
model, beside the user's own KPIs and their room on the accounts serving it, with the required attribution. Display only; spec in `usage-kpis`.

### D10. Usage KPIs, no Grafana
One per-user KPI API with server-enforced scopes: **me** (own requests and own accounts), **group**
(adds the group's accounts and people), **all** (admins only; a member gets 403). Data comes from
KeyConnect's `request_events` table (hooks → Redis stream in `redis-kc` → `keyconnect-api`; events
wait in the stream up to 24 h if `keyconnect-api` is down); LiteLLM's spend logs are read only for a
cost cross-check. The six metrics tabs in the web client
are the only metrics UI; there is no Grafana and no Prometheus. Admins see traffic, spend and request
logs in the LiteLLM admin site. Failed-over requests count as successes with a failover flag.
Buckets: 1 h → 1 min, 24 h → 15 min, 7 d → 1 h, 30 d → 1 day.

### D11. Identity and groups as isolated tenants (Keycloak)
Keycloak is the default identity provider and ships in the compose stack; it can federate
GitHub/Google or a company directory. Users, their group and the `keyconnect-admin` role come from
Keycloak; KeyConnect keeps only a synced copy, keyed by Keycloak group id (a rename keeps
everything).

A group is a tenant. Each user belongs to exactly one group; a user in no group or in two or more is
denied ("Your account needs exactly one group"). Inside a group everyone sees everyone: members,
accounts, sharing and usage. Nothing crosses groups: users never see other groups' people, accounts
or usage, and routing only uses accounts of the caller's group. Every web, desktop and model
request resolves group and role from the synced copy, not from token claims; access tokens live 5
minutes.
- **Keys follow membership:** suspension is LiteLLM `/key/block` (unblock on restore) and a move
  is `/key/update` with the new team (spike 2.12 passed; no re-issue fallback). A user with 0 or 2+
  groups has keys blocked, gifts and asks ended and own accounts paused until back to one group.
- **Changes apply at once:** a Keycloak event listener (internal network, HMAC-signed) tells
  `keyconnect-api` about group changes and disabled users (target under 10 s; the 5-minute sync is
  the backstop). A deleted group: members denied, keys suspended, gifts and asks end, accounts
  paused. Nested subgroups count as two groups. A move ends the user's
  gifts given and received, closes open asks, clears the queue and pins, moves the user's own
  accounts and keys to the new group; a disable revokes the keys.
- **Admins are the one cross-tenant exception:** read-only in KeyConnect (all groups in the
  metrics tabs); in the LiteLLM admin site `proxy_admin` can write, and drift is reconciled. Their own
  keys, routing and sharing stay in their own group; an admin without a group sees "You have no
  group" for Me and My group, and All groups works.

### D12. Two clients with separate jobs
- **Desktop app (everyone): background notifier with quick actions.** Lives in the menu bar / system
  tray (no dock window), opens at login. Clicking the tray icon opens a small popover: Accounts
  (tokens left, "Don't let others go over" slider, "Give away what I won't use", gifts you give,
  your queue, connect a subscription, sign in again) and Asks ("Yes, give 10%", "No thanks", stop a
  gift, ask someone for tokens). All copy in plain words (D8). Right-clicking gives a tray menu with
  the same quick actions. Sharing actions exist only in the desktop app.
  Events reach the app over server-sent events at `/api/app/events` (bearer token, `Last-Event-ID`
  resume, missed events kept 14 days); if that channel is down the app polls every 60 s. System
  notifications for asks, answers, expiring logins and a nearly used gift; where an OS can't show
  action buttons, clicking the notification opens the popover. A setup wizard on first run (server,
  Keycloak sign-in in the browser, notifications, open at login) can be run again from Settings.
  The app signs in with `offline_access` (its session survives browser sign-out), sends a device
  label for the devices list, sends `X-KeyConnect-App: <version>` (426 below `minAppVersion`), reads
  `/api/public/config` (issuer, client ids, API version, features) before sign-in and accepts it only if
  the issuer is on the same origin as the server, and accepts only https authorize URLs and loopback redirects with the
  expected path and `state`. Without an OS secret service (some Linux setups) it keeps tokens in
  memory and asks to sign in at each start.
  No API keys, no tool setup and no admin screen. Mockup: `mockups/app/`.
- **Web client: everything else after sign-in.** Sign-in is Keycloak's (D14); the web client has no
  sign-in form and no public page. Routes are real paths: `/` opens `/metrics`. The sidebar has
  **API access** at `/api-access` (base URL, API keys, copy-only tool snippets; D4), **Desktop app**
  at `/download` (OS switch, download, "Open in app", every installer, signature check) and the metrics tabs (Overview, Cost and tokens,
  Performance, Reliability, Accounts, People; scope Me / My group, time range). Members see their
  group; admins also get "All groups". There are no admin pages or admin links (D17). The web client
  shows the number of open asks with "Answer in the desktop app". Mockup: `mockups/web/` and
  `mockups/web/#/keycloak` (login theme).
- **One installer for every team.** No server address, domain or group is compiled into the app.
  "Open in app" passes only the server address; the app shows it and asks to confirm on first use,
  then signs in with its own PKCE flow. Otherwise the user types the server address once.
- Both use the same tokens, three themes and quota colours (`ui-contract.md`). The default theme is
  the system setting (light or dark; "more contrast" picks high contrast); users can choose light,
  dark or high contrast, remembered per device.

### D13. Mockup first, copied 1:1
Both mockups are approved before implementation. The specs follow them exactly and the live
clients copy their screens, copy, components and tokens 1:1, except the review-cycle changes
recorded here and in `reviews/` (no "Open full metrics", `sk-kc-` keys, open-asks hint,
`/api-access`, revoke "within a minute", signed-in devices, download signature block). The web client uses real
paths where the mockup uses hash routes. The UI never names internal tooling.

### D14. Web and API security
- **Route classes (each route exactly one):** browser `/api/web/*` (`__Host-` cookie, HttpOnly,
  Secure, SameSite=Strict, + CSRF); desktop `/api/app/*` (Keycloak bearer, `azp` = desktop client);
  model `/v1/*` (API key); sign-in `/api/web/auth/*` (login-transaction cookie); public `/healthz`,
  `/api/public/config`, static web assets, update manifest and update files at `/updates/<version>/`
  (signed); Keycloak back-channel logout `/api/keycloak/backchannel-logout` (logout-token check); `/internal/*` (compose
  network only, 404 from Caddy); installers at `/downloads/<version>/` (signed URL, short expiry).
  Encoded slashes are rejected except inside `/v1/models/{id}`. Caddy matchers are
  segment-exact.
- **Sign-in is Keycloak's login page with a KeyConnect theme,** served under `/auth` on the same
  domain: `login`, error states, `login-otp`, `login-reset-password`, identity-provider buttons
  (shown only for configured providers), `webauthn-authenticate`. "Keep me signed in" is Keycloak
  remember-me and doesn't change KeyConnect's session timeouts. KeyConnect code never receives
  passwords or OTP codes; no password grant. Brute-force detection, lockout and password policy are
  Keycloak's. Sign-out ends the Keycloak session (RP-initiated logout). Every page the realm can show
  (required actions such as update password, OTP and security-key setup, reset password, error, info,
  page expired, logout confirm, select authenticator) renders with the KeyConnect layout and components:
  the theme keeps `parent=base` with its own `template.ftl` and overrides each page whose base markup the
  `kc*Class` hooks cannot restyle (Keycloak's `keycloak.v2` look and Keycloakify do not fit a plain JS
  web client). An L3 test visits each page.
- **Sessions:** Authorization Code + PKCE through a backend-for-frontend; tokens stay on the server.
  The BFF uses Authlib (its `OAuth2Client` sending through our httpx client, joserfc, `CodeIDToken`) for the
  authorize redirect, state, nonce and PKCE generation, the code exchange, refresh and every id-token and
  JWT check (RS256 only; iss, aud, azp, exp, iat, nonce, at_hash); KeyConnect code keeps only the login
  record, the cookies, JWKS caching and the session and gate logic. Authlib's Starlette integration is not
  used: it keeps state in a client-side signed session cookie, which our cookie rules forbid.
  A separate `__Host-kc-login` cookie (SameSite=Lax, 10 minutes) carries only an opaque browser binding;
  login records live in Redis keyed by binding and state, so several tabs may sign in at once.
  Idle timeout 8 h, absolute 30 days, access tokens 5 minutes, rotating refresh tokens refreshed
  single-flight per session through a Redis lock shared by every `keyconnect-api` replica, back-channel logout. Realm values are part of the deployment: SSO idle
  8 h, SSO max 30 days, remember-me 30 days, "Revoke refresh token" on.
- **Desktop app:** public PKCE client via the system browser and a loopback redirect; refresh tokens
  in the OS keychain, rotating with reuse detection (a replayed token revokes the session). The web
  client lists signed-in devices with Revoke.
- **Admin hosts:** `gateway.<domain>` (LiteLLM admin site) and `kcadmin.<domain>` (Keycloak admin
  console via `KC_HOSTNAME_ADMIN`; Keycloak runs at `/auth` on the main host, where Caddy cleans paths
  and blocks `/auth/admin`). Caddy `forward_auth` (admin hosts only) to
  `keyconnect-api` gives each admin host its own host-scoped session (client `kc-gate`) that requires
  `keyconnect-admin`, an `acr` proving a second factor (unenrolled admins must enrol) and a sign-in
  within 12 h; the gate session lasts 8 h and `/internal/authz` re-checks role and session on every
  request. `keyconnect-admin` is a composite role that includes the realm's `realm-management`
  roles, so the same admins use the Keycloak console. Admins beyond the first five (by grant time)
  are refused at `gateway.<domain>` ("LiteLLM admin seats are full"). LiteLLM's UI then signs in with its own SSO against the same Keycloak, silently;
  its password and master-key logins are blocked at the gate (*spike*). Break-glass: `kc.sh
  bootstrap-admin` and LiteLLM's UI reached inside the compose network (`docker compose exec` or an
  SSH tunnel; nothing but 80/443 is published; `docs/deploy.md`). LiteLLM management paths (`/key/*`, `/model/*`, `/team/*`, `/user/*`,
  `/reload/*`, `/config/*`, `/global/*`, `/spend/*` …) are blocked on the main host and allowed on
  the gateway host only with an admin session; `keyconnect-api` uses them on the internal network.
  LiteLLM UI login with a virtual key is off.
- **Authorization on the server, per request,** from the token or key, never from client input.
- **Browser hardening:** strict CSP (`style-src 'self'`; mockup inline styles become classes) without
  inline script on responses `keyconnect-api` serves
  (Keycloak sets its own on `/auth`), `frame-ancestors 'none'`, HSTS (preload is the operator's
  choice), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, CORS locked to the
  site origin.
- **Outbound fetches (SSRF guard):** external provider and catalog fetches go only to allowlisted
  hosts over HTTPS, connect to the validated public IP (no rebinding), follow no redirects, 30 s
  timeout, size cap; internal services and the operator webhook have their own allowlist. Client IP is
  Caddy's remote address unless the operator sets `trusted_proxies`; signed-in routes rate-limit per
  user. Caddy logs redact query strings.
- **Abuse and audit:** rate limits on the KeyConnect API and key endpoints; provider credentials and
  API keys encrypted at rest and never returned after creation (admins can see deployment
  credentials in the LiteLLM admin site, which is why that host needs a second factor); asks are
  limited (D8); every key action, gift change, reconcile correction and Keycloak admin event goes to
  an append-only `audit_events` table kept 1 year (purged by a separate DB role; younger rows can't
  be deleted). Attribution of LiteLLM-side edits is best effort within 2 minutes.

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
  loopback port the provider expects (or shows the device code), and posts the whole redirect URL
  back; the server checks `state` and holds the PKCE verifier (D6). Token
  exchange, refresh, provider definitions (D6) and quota fetchers live once, in Python. A new or
  changed provider ships with a server update, not an app release. Replaces the earlier
  `@earendil-works/pi-ai` desktop dependency.
- **Server API contract:** OpenAPI from `keyconnect-api`; the Rust client is generated from it and
  checked in CI, so a server change that breaks the app fails the build.
- **Platform limits (spike):** tray click events on Linux, notification action buttons and updates
  for .deb/.rpm differ per OS. Fallbacks: the tray menu on Linux, clicking a notification opens the
  popover, and .deb/.rpm installs show "Update available" with a link to the Desktop app page.
- **Version compatibility:** `/api/public/config` reports the API version, feature flags and
  `minAppVersion`; the app uses only features the server lists, must update below `minAppVersion`
  (`/api/app/*` answers 426),
  and shows "Your server and app versions don't match" on a different major. The app refuses an
  update older than the installed version. The updater endpoint is set at runtime to the connected
  server (*spike*).

### D16. Deployment: one Docker Compose stack, installers shipped with each release
- **Stack on the remote server (Docker Compose, one `.env`, pinned `KEYCONNECT_VERSION`):**
  - `proxy`: Caddy with automatic TLS. Main host `<domain>`: `GET /v1/models` and `GET /v1/models/{id}` to
    `keyconnect-api`; `POST /v1/messages/count_tokens` to `keyconnect-api` (spike 2.8: LiteLLM runs no
    hooks on it, so `keyconnect-api` validates the key, picks an account of the caller's group with the
    routing rules and forwards it; no quota cost); only `POST /v1/responses`, `/v1/chat/completions`,
    `/v1/messages` to LiteLLM; every other `/v1` path and method 404; `/auth` to
    Keycloak (`/auth/admin` blocked), everything else (`/`, `/metrics…`, `/api`) to
    `keyconnect-api`. Admin hosts `gateway.<domain>` and `kcadmin.<domain>` behind `forward_auth`
    (D14). Domain set by `KEYCONNECT_DOMAIN` (placeholder `keyconnect.example.com`).
  - `litellm`: `FROM` the official image by digest plus only the `keyconnect-plugin` package and
    config, one worker per container. LiteLLM's `/health/readiness` has no hook, so the plugin serves
    its own `GET /ready` on an internal port (compose network only): 503 until the first ledger copy
    is loaded, then 200 for good (a later `redis-kc` outage is served degraded). Caddy load-balances
    the LiteLLM replicas with active health checks on `/ready` and answers 503 when none is ready.
  - `keyconnect-api`: Python (uv, FastAPI). Web client, KPI API, BFF sessions, auth gate, catalog
    job and map serving, provider OAuth, LiteLLM sync and reconcile, events, installers.
  - `keycloak`: `FROM` the official image plus the KeyConnect login theme and the `keyconnect-events`
    event-listener SPI (HMAC-signed group and disable events), pre-built (`kc.sh build`).
  - `postgres` (separate databases for LiteLLM, KeyConnect, Keycloak), `redis` (LiteLLM state, rate
    limits), `redis-kc` (KeyConnect ledger, no eviction, AOF), `backup` (scheduled encrypted dumps).
  - One-shot jobs: `migrate` (KeyConnect schema only; LiteLLM and Keycloak migrate themselves),
    `model-map-init` (D3), `installers-init` (replaces the version's directory in the `downloads`
    volume from a minimal image that has `cp`).
- **Installers are built in CI, never on the server:** macOS .dmg (signed, notarized), Windows .msi
  x64/ARM64 (signed), Linux AppImage/.deb/.rpm for x64 and arm64 (.rpm GPG-signed, detached GPG
  signatures for .deb and AppImage, public key on the Desktop app page). File names are set by the
  release step. Signing keys live in the CI secret store and only the release workflow uses them.
- **Two update paths.** (1) Project repo: Renovate tracks LiteLLM `main-stable` and pins the new
  digest in a pull request; the conformance suite gates it (D5); a merge leads to a release tag,
  which builds multi-arch images (cosign-signed), installers, `SHA256SUMS`, the signed update
  update-file signatures and the `keyconnect-installers` image (CI builds no manifest). (2) Operator: bumps `KEYCONNECT_VERSION`
  (Renovate or by hand), then runs `ops/upgrade.sh`: verify cosign signatures, take a backup, pull,
  restart. CI signs each update file; `keyconnect-api` builds the update manifest with its own URLs.
- **Rollback:** a Postgres backup is taken before every upgrade. KeyConnect migrations are
  expand/contract, so the previous minor version runs on the new schema. CI compares LiteLLM's
  Prisma migrations between digests and Keycloak and Postgres major versions between releases; if a
  step is destructive or crosses a major, rollback means restoring the backup.
- **Operations:** health checks on every service; nightly encrypted Postgres dumps (14 daily + 8
  weekly kept) by the `backup` service, a monthly CI restore drill on a CI-made dump and
  `ops/restore-check.sh` for operators; the encryption key and `.env` secrets backed up
  separately; operator alerts to a configurable webhook (backup failure, catalog older than 6 h,
  reconcile drift, refresh failures above 20% of accounts, admin-host sign-in failure bursts);
  `uv`, `cargo` and `npm` audits with no high or critical finding before a release; logs to stdout
  without content or secrets (D1).

### D17. One admin interface: the LiteLLM admin site (plus Keycloak for people)
- **No admin pages in KeyConnect, and no link to admin.** Admins use LiteLLM's own admin site,
  unchanged, at `gateway.<domain>`, with our logo and favicon (*spike:* `UI_LOGO_PATH`,
  `UI_LOGO_PATH_DARK`, `LITELLM_FAVICON_URL` on the pinned version). People and groups are edited in
  the Keycloak admin console at `kcadmin.<domain>`. Neither the web client nor the desktop app links
  to either; admins bookmark them. Both hosts are behind the admin gate (D14).
- **Where each admin job lives:**
  - *Accounts* are LiteLLM deployments with `model_info` fields `kc_account`, `kc_owner`,
    `kc_group`, `kc_plan`, `kc_token_expires`, `kc_status`, `kc_models`, written only when account
    state changes. Quota is in the metrics tabs (All groups). Health and test connection are
    LiteLLM's. LiteLLM stores the deployment key encrypted with its salt key (verified on v1.109.1).
  - *Sharing rules:* Keycloak group attribute `keyconnect.sharing` (JSON: `highestLimit`,
    `defaultLimit`, `biggestGift`, `leftoverMargin`, `askExpiryDays`, `providerHighestLimit`), realm
    defaults in KeyConnect's config (git). Integers in steps of 5; 10 ≤ highest ≤ 100, default ≤
    highest, 5 ≤ biggest gift ≤ highest. A malformed value keeps the last valid one, logs and alerts.
  - *Gateway updates:* pull requests (D16). *Settings:* deployment config, changed through git.
  - *Audit:* KeyConnect's `audit_events` table, Keycloak admin events and the git history.
- **Reconcile** every 5 minutes and after each change. KeyConnect keeps a desired-state record per
  account. It overwrites only credentials and `kc_*` fields of active accounts. An admin's
  *disable* (`kc_status: paused` in model_info, unless the spike finds a native flag) pauses the
  account (shown to the owner). A deployment missing after a successful KeyConnect write counts as an
  admin delete; if more than 20% vanish at once (restore or crash) they are recreated and alerted. An admin's *delete* marks it "removed by
  admin": polling and refresh stop, its gifts end, it leaves every queue, the owner is notified, and
  it returns only when the owner reconnects. Keys deleted in LiteLLM stay revoked (owner notified).
  Keys, teams or deployments created in LiteLLM outside KeyConnect are disabled at the next
  reconcile, logged and alerted. The actor of a LiteLLM-side change comes from the admin gate's log
  when it matches, else "unknown admin (LiteLLM admin site)".
- **One owner per thing:** Keycloak owns people, groups and sharing rules; KeyConnect owns keys,
  limits, accounts and the model map in LiteLLM; LiteLLM owns aliases, fallbacks, guardrails, MCP
  and cache (KeyConnect only reads them; the routing strategy still applies isolation to them).

## Spike results (task group 2, LiteLLM 1.109.1)

Reports with evidence and the tests to keep are in `docs/research/spikes/`. They override the text above
where they differ.
- **Routing (2.1–2.5):** the pinned build has no Rust router core; the Python core always calls our strategy.
  There is no Router until the first deployment exists, so the startup self-check counts "no router yet" as
  not serving. A `router_settings.routing_strategy` write silently removes the strategy on every replica,
  which makes the per-request check of the bound selector mandatory; reconcile alerts on that setting.
  LiteLLM re-invokes the strategy on retry but does not exclude the failed deployment, so the strategy
  skips `previous_models` / `_retry_skipped_deployment_ids` itself (new internal touchpoints, covered by
  conformance). `/model/update` re-adds only the changed deployment; new/update propagate in under 1 s and
  delete in up to 10 s, so `coordination_redis` is set explicitly. Cost-map reloads go to every replica.
  Wildcards route new ids at once; an empty candidate list is a KeyConnect 404, and bare ids are mapped in
  the pre-call hook.
- **Protocol (2.6–2.9, 2.14):** conversation-key order is `prompt_cache_key`, header `session-id` /
  `x-client-request-id` (pi), `x-claude-code-session-id`, `x-session-id`, `metadata.user_id` (opaque), then
  the hash. The ignorable-fields allowlist per dialect and target family is in the 2.7 report (for example
  `prompt_cache_key` is removed before a Claude target). Claude Code stays on `/v1/messages`, where every
  needed hook runs. Failure origin: `gateway` for `keyconnect_*` errors, `provider` only when the exception
  has `failed_deployment_id` and `litellm_response_headers`, else `litellm`; a Claude 529 is overload,
  not an account fault. LiteLLM passes empty 200 answers as success, so the plugin output guard is
  required (502 `keyconnect_empty_output`, also for streams).
- **Accounts and admin (2.10–2.13):** ChatGPT deployments need `custom_llm_provider: chatgpt` (LiteLLM adds
  its Codex system prompt). Copilot uses the fallback, an `openai/` deployment with the Copilot headers and
  the token in `api_key`. Tokens never go in `extra_headers`. The SSO cap counts every LiteLLM user row,
  so `disable_auto_add_proxy_admin_to_teams: true` is set (`disable_env_credential_login` stays off so the
  break-glass master-key login inside the compose network works; the admin gate blocks password and master-key
  logins on `gateway.<domain>`) and
  KeyConnect never calls `/user/new` or `/team/member_add`. The `sk-kc-` prefix, `/key/block` and team
  moves work and reach both replicas in under 0.2 s; key values are checked for collisions because
  LiteLLM silently keeps an existing key. Branding variables work with PNG/ICO; reconcile alerts on any
  `api_base` change. Because 2.12 passed, the key fallbacks (default `sk-` prefix, delete and re-issue
  on suspension, re-issue on a failed team move) are not built; their tasks were removed. The admin
  site's dark logo follows LiteLLM's own theme toggle, not `prefers-color-scheme`.
- **Found while building (parent decisions):** LiteLLM runs `async_post_call_success_hook` only for whole
  answers; streams are guarded by the iterator hook. Output items with no form in the client's dialect
  are caught by the deployment-level hooks (before the Responses bridge drops them) and end the answer
  with 502 `keyconnect_unrepresentable_item`. LiteLLM's `/v1/messages` handler re-sends an "invalid
  thinking signature" 400 with thinking stripped; the plugin patches
  `should_retry_anthropic_messages_on_http_error` to stop it (second internal touchpoint, D2). A
  `previous_response_id` answered in another group gets 409 `keyconnect_conversation_moved`. Z.ai GLM is
  a key-paste subscription (no OAuth source exists). A stream that sends only keepalives is cut at the
  600 s total timeout, so reservations of long streams are bounded by it.
- **Desktop (2.15):** the Linux tray menu carries every popover action; notification buttons work on all
  three OSes (register the handler first, unique titles); .deb/.rpm keep the "Update available" link.
- **count_tokens (2.8):** answered by `keyconnect-api` for the caller's own group (decision after the spike).
- **2.16** (pi + Claude Max end to end) runs after the Claude login exists (group 6).

## Risks / Trade-offs

- Sharing consumer subscriptions may violate provider ToS → opt-in, private by default; first-party
  OAuth client ids are a ToS risk the operator accepts.
- Anthropic may require more than the token for subscription use → the harness's job (pi, via its
  KeyConnect extension); errors pass through. Early acceptance spike: pi + Claude Max through
  KeyConnect, multi-turn thinking + tools. If it fails, Claude subscriptions work only from harnesses
  that add what Anthropic requires.
<!-- claude-code-compat -->
- Claude Code compat (D2) makes KeyConnect present pi's requests to Anthropic as Claude Code on
  Claude subscriptions → may breach Anthropic's consumer terms and risk a ban of the subscription
  account; the operator accepts it by leaving `compat.claudeCode.enabled` on (default) and can turn
  it off. The pinned Claude Code version ages: an admin bumps `compat.claudeCode.version` by hand.
<!-- /claude-code-compat -->
- The official LiteLLM image may ship `litellm-enterprise` under its own licence → we neither import
  nor enable it; licence review is an open question.
- KPIs read LiteLLM's spend tables only for a cost cross-check → spend-log contract test per bump.
- One internal touchpoint (`router.set_custom_routing_strategy`) → conformance test on every bump,
  fail closed, fallback design in D1.
- A second internal touchpoint, the patched `should_retry_anthropic_messages_on_http_error` (no resend
  with thinking stripped, D2) → pinned in architecture.md section 5 and tested by conformance on every bump.
- models.dev is a community catalog → validation bounds, last good copy, LiteLLM baseline, OpenRouter
  gap-filler, logged large changes (D3).
- Admins can read deployment credentials in the LiteLLM admin site → admin gate with second factor
  and recent sign-in; LiteLLM's Postgres volume on an encrypted disk.
- Owners who turn on leftovers can have their reserve used near the reset → stated in the UI (D8).
- Sharing needs the desktop app → stated in the web client.
- Rate limits fail open while redis-kc is down or full (security review 14.2 L6) → accepted: Keycloak's brute-force
  detection still guards passwords, and every request keeps its normal authentication and authorization checks.
- Admin web sessions read all groups' KPIs without a second factor, and the master realm's endpoints are reachable on
  the main host (security review 14.2 L11) → accepted: KPI reads are not admin actions (D12), the bootstrap password is
  48 random hex characters, and the realm password policy and brute-force detection apply.

## Open Questions

Resolved: one Keycloak group per user (enforced, D11); sign-in order Claude, Gemini, Kimi, the rest;
configurable domain; Claude identity is the harness's job; no Grafana or Prometheus.

Still open, each a spike task in `tasks.md` with the fallback it can trigger:
- Rust router core honours a Python strategy (fallback: per-model deployments + pre-call rejection).
- Strategy re-invoked on retry with the failed account excluded (fallback: no gateway retry).
- Which management calls replace the Router; `/model/update` side effects and replica propagation
  (fallback: batch writes, re-install the strategy).
- Per-process cost-map reload (fallback: rolling restart of LiteLLM replicas).
- What pi and Claude Code send as conversation keys (fallback: key + first-message hash).
- pi's exact request shapes per family under `drop_params: false` (fallback: extend the ignorable list).
- Hooks that run on the `/v1/messages` passthrough (fallback: route Claude Code through the bridge).
- How the failure hook tells provider errors from LiteLLM's own (fallback: KeyConnect-only cooldowns
  set from the success/failure payload status).
- ChatGPT and Copilot token injection (fallback: OpenAI-compatible deployment or `CustomLLM`).
- LiteLLM free SSO cap and blocking its password/master-key UI login (fallback: LiteLLM UI only over
  the SSH tunnel).
- Custom key prefix `sk-kc-` (resolved: spike 2.12 passed, no fallback).
- Logo settings on the pinned version (fallback: no branding).
- Empty-200 answers: an upstream 200 with no output items is turned into an error, never passed as
  success (verify LiteLLM's behaviour).
- Wildcard deployments with the served model map: a new model id routes and is costed without a
  restart (fallback: KeyConnect registers each new model as its own deployment per account).
- LiteLLM `/key/block` and `/key/update` team moves (resolved: spike 2.12 passed, no fallback).
- Tauri: Linux tray clicks, notification actions, runtime updater endpoint, .deb/.rpm updates.
- pi + Claude Max end to end (see Risks).
- Code-signing identities; Artificial Analysis terms for many users; `litellm-enterprise` licence;
  pi dynamic model refresh.
