# gateway-runtime Specification

## Purpose
Defines how KeyConnect runs on unmodified, auto-updated LiteLLM: the extension-point boundary between LiteLLM, the thin keyconnect-plugin and the keyconnect-api service, the single routing locus and its shared state, affinity, failover, retry and cooldown, the `/v1` surface, the live model catalog, and the LiteLLM update pipeline.

## Requirements

### Requirement: Unmodified LiteLLM image
The gateway image SHALL be built `FROM` the official LiteLLM image pinned by digest, adding only the keyconnect-plugin package and configuration. It MUST NOT contain a fork or a source patch. KeyConnect MUST NOT import or enable `litellm-enterprise` and MUST use no licensed LiteLLM feature; the official image may ship that package under its own licence, and its licence review is an open question.

#### Scenario: Gateway image contents
- **WHEN** the gateway image is built for a release
- **THEN** its base layer is the official LiteLLM image referenced by an immutable digest
- **AND** the only additions are the keyconnect-plugin package and configuration files

#### Scenario: No enterprise feature enabled
- **WHEN** the plugin and configuration are scanned in CI
- **THEN** no module imports `litellm_enterprise` and no configuration key enables a licensed feature

#### Scenario: The known orjson flaws are gone
- **WHEN** the built gateway image runs the published triggers of GHSA-8w9h-qcf8-jg86, GHSA-gxwc-9pfr-x84p and GHSA-x24x-6cph-g679
- **THEN** none reproduces, and `import orjson` loads `meteorjson`

### Requirement: Plugin install leaves LiteLLM unchanged
The plugin SHALL be installed with `pip install --no-deps`, with its dependencies pinned to versions compatible with the pinned LiteLLM image. A CI hash check MUST prove that every LiteLLM package file and every dependency file in the gateway image is identical to the official image.

#### Scenario: Hash check after install
- **WHEN** CI compares file hashes of the installed LiteLLM package and its dependencies in the gateway image against the official image
- **THEN** every hash matches and the build passes

#### Scenario: Plugin would change a dependency
- **WHEN** a plugin change would upgrade `httpx` inside the gateway image
- **THEN** the hash check fails and the image is not released

### Requirement: Public extension points with documented exceptions
The plugin SHALL reach LiteLLM through public callbacks from `litellm_settings.callbacks` (pre-call, success logging, post-call success, failure, streaming iterator and deployment-level hooks). Documented exceptions, pinned to the LiteLLM digest and covered by conformance: `router.set_custom_routing_strategy`, and a patch of `should_retry_anthropic_messages_on_http_error` so no request is re-sent with thinking stripped (D2). Other logic SHALL live in keyconnect-api.

#### Scenario: Hooks are active after startup
- **WHEN** the gateway starts with the KeyConnect configuration
- **THEN** the KeyConnect pre-call, success logging, failure and streaming iterator hooks run on every proxied request
- **AND** the post-call success hook runs on every non-streamed request (LiteLLM runs it for whole answers only)
- **AND** the router's routing strategy is the KeyConnect strategy

### Requirement: One routing locus
The KeyConnect routing strategy SHALL be the only place that selects a deployment, applying group isolation, the model allow-list, sharing, limits, gifts, the queue and the fair split (see `quota`, `share-requests`). It SHALL read membership, sharing rules and the ledger only from `redis-kc`; `/v1` MUST NOT call keyconnect-api. The caller's group SHALL come from KeyConnect's membership, never from token claims or the key's LiteLLM team. The pre-call hook MUST only validate and reject.

#### Scenario: Pre-call hook does not route
- **WHEN** a valid request passes the pre-call hook
- **THEN** the hook leaves the target deployment unset and the routing strategy picks it

#### Scenario: Group isolation in the strategy
- **WHEN** a caller in group "platform" requests a model served only by an account in group "research"
- **THEN** the strategy selects no deployment of group "research"

#### Scenario: Key team differs from membership
- **WHEN** a key still carries LiteLLM team "research" while KeyConnect's membership in `redis-kc` puts its owner in group "platform"
- **THEN** the strategy routes the request as group "platform"

#### Scenario: No keyconnect-api call on the request path
- **WHEN** a caller sends `POST /v1/responses` and the strategy routes it
- **THEN** no request is made from LiteLLM to keyconnect-api for that request

### Requirement: Routing latency budget
KeyConnect SHALL add at most 10 ms at p95 and 25 ms at p99 to a model request, measured against plugin-off clones of the same LiteLLM replicas at 70% of each mode's own measured capacity (at most 50 in flight per replica) and at concurrency 1. The plugin SHALL cost at most 3 ms of CPU per request; its capacity cost SHALL be reported. `GET /v1/models` SHALL answer within 100 ms at p95 with a warm `/key/info` cache.

#### Scenario: Routing overhead under load
- **WHEN** each mode's capacity is measured and an open-loop load at 70% of it runs for 10 minutes per mode, plugin on and off alternated, against a stubbed provider
- **THEN** p95 with the plugin minus p95 without it is at most 10 ms, the p99 difference at most 25 ms, the CPU per request difference at most 3 ms, and the capacity difference is reported

#### Scenario: Routing overhead at concurrency 1
- **WHEN** one request at a time per replica is sent with the plugin on and off
- **THEN** the added latency is at most 10 ms at p95 and 25 ms at p99

#### Scenario: Model list latency
- **WHEN** a load test calls `GET /v1/models` with keys whose `/key/info` result is cached
- **THEN** the p95 response time is at most 100 ms

### Requirement: Routing strategy re-installs itself
On every model request the strategy SHALL check that it is the router's installed strategy and re-install itself when a router rebuild replaced it. Only when the re-install fails MUST the request be rejected with HTTP 503 and error type `keyconnect_routing_unavailable`; the gateway MUST NOT fall back to LiteLLM's default routing.

#### Scenario: Router rebuilt by a management call
- **WHEN** a `/model/update` call replaces the Router object and a model request arrives
- **THEN** the strategy re-installs itself and routes that request

#### Scenario: Re-install fails
- **WHEN** the router's strategy is not the KeyConnect strategy and re-installing it raises an error
- **THEN** the request receives HTTP 503 with error type `keyconnect_routing_unavailable`
- **AND** no deployment is called

### Requirement: LiteLLM routing state turned off
The KeyConnect ledger SHALL be the single source of truth for pins and cooldowns. LiteLLM MUST run with `session_affinity`, `responses_api_deployment_check` and API-key deployment affinity off and `disable_cooldowns: true`. KeyConnect model groups MUST have no LiteLLM fallbacks and no mid-stream fallback. `num_retries` SHALL be 0 unless the gateway retry requirement enables 1.

#### Scenario: Provider 429 cools down only in the ledger
- **WHEN** a provider answers an account with HTTP 429
- **THEN** the cooldown is recorded in the KeyConnect ledger and LiteLLM puts no deployment into its own cooldown

#### Scenario: No mid-stream fallback
- **WHEN** a stream from account A fails after 3 events were sent to the client
- **THEN** LiteLLM does not continue the stream on another deployment or model

### Requirement: Separate Redis for the ledger
KeyConnect's ledger SHALL live in a separate Redis `redis-kc` under `kc:`, with `maxmemory-policy noeviction` and AOF on, changed only atomically. It holds window usage, reservations, gifts and their reservations, queue, cooldowns, pins, 15-minute active sets, rolling 7-day settled spend per account (written by the success hook from the request cost), tokens-per-percent, pace history, membership and sharing rules.

#### Scenario: Two replicas see one ledger
- **WHEN** replica 1 reserves window usage for a request on account A
- **THEN** replica 2 sees that reservation in `redis-kc` before its next routing decision for account A

#### Scenario: Ledger instance settings
- **WHEN** the running `redis-kc` configuration is read
- **THEN** `maxmemory-policy` is `noeviction` and `appendonly` is `yes`

#### Scenario: Settled spend recorded
- **WHEN** a request on a dollar-plan account succeeds with a cost of 0.42 USD
- **THEN** the success hook adds 0.42 USD to that account's rolling 7-day settled spend in `redis-kc`

### Requirement: Durable ledger state rehydrated from Postgres
Gifts, queue, cooldowns, limits, membership and sharing rules SHALL be written to Postgres (KeyConnect database, the system of record) on every change, mirrored into `redis-kc` by keyconnect-api on every change and rehydrated into `redis-kc` at start. Pins and reservations SHALL be ephemeral and MUST NOT be restored.

#### Scenario: Ledger Redis restarted empty
- **WHEN** `redis-kc` restarts with no data while account A has 1 active gift and a cooldown ending in 20 minutes
- **THEN** after rehydration the gift and the cooldown apply again before any shared source is routed
- **AND** pinned conversations route fresh on their next turn

#### Scenario: Membership change mirrored
- **WHEN** a realm admin moves Ben from group "platform" to group "research" in the plugin
- **THEN** keyconnect-api writes Ben's new group to Postgres and `redis-kc` in that request, and Ben's next request routes as group "research"

### Requirement: Reservation lifecycle
The strategy SHALL pick the candidate account first, then reserve in that account's unit, for every request including the owner's. The estimate SHALL be the caller's median token cost for the model converted with the account's observed tokens-per-percent, default 0.5% of the window (or of the weekly budget). Reservation MUST be idempotent per request id. It SHALL expire after 10 minutes, MUST be released on failure, cancel or disconnect, and a reaper clears leftovers.

#### Scenario: Client disconnects mid-stream
- **WHEN** a client disconnects 5 seconds into a streamed response
- **THEN** the request's reservation is released or settled and no longer counts against the account

#### Scenario: Worker crashes
- **WHEN** a LiteLLM worker crashes while holding a reservation
- **THEN** the reservation stops counting at most 10 minutes after it was taken

#### Scenario: Strategy called twice for one request
- **WHEN** the strategy runs twice for request id `req-42` on account A
- **THEN** account A holds exactly one reservation for `req-42`

#### Scenario: No history yet
- **WHEN** a caller with no prior requests for the model is routed to a percent-window account
- **THEN** the reservation is 0.5% of that account's window

### Requirement: Account metadata written only on state change
The `kc_*` model_info fields SHALL be written only when account state changes (status, plan, owner, group or allowed models) and never for usage. They are for display and MUST NOT be read for enforcement.

#### Scenario: Usage does not write model_info
- **WHEN** account A serves 100 requests and its status does not change
- **THEN** no `/model/update` call is made for account A

#### Scenario: Status change writes model_info
- **WHEN** account A moves from active to needs login
- **THEN** one `/model/update` call writes the new `kc_status`

#### Scenario: Routine refresh updates the expiry
- **WHEN** account A's token is refreshed and its status does not change
- **THEN** one `/model/update` call writes the new `api_key` and `kc_token_expires` together

### Requirement: Degraded mode for shared sources
Each replica SHALL keep an in-memory copy of the ledger, membership included, refreshed every 30 seconds. `redis-kc` counts as unavailable for a request when a command fails or exceeds a 500 ms timeout (no circuit breaker). Then the strategy SHALL serve the caller only from the caller's own accounts using that copy, MUST NOT route to shared accounts, gifts or other groups, and SHALL log the condition. It MUST never fail open across groups. keyconnect-api being down SHALL NOT change routing.

#### Scenario: Ledger Redis down
- **WHEN** `redis-kc` is unreachable and a caller with one own Claude account and a gift requests a Claude model
- **THEN** the request is served only by the caller's own account
- **AND** a log entry records that shared sources are disabled

#### Scenario: Cooldown kept while Redis is down
- **WHEN** `redis-kc` is unreachable and the replica's last copy shows the caller's own account in cooldown
- **THEN** the strategy does not route to that account

#### Scenario: keyconnect-api down
- **WHEN** keyconnect-api is stopped, `redis-kc` is up and a caller has a gift on Ana's account
- **THEN** the strategy still routes the caller to the gifted account

#### Scenario: Slow ledger command
- **WHEN** a `redis-kc` command for a request takes longer than 500 ms
- **THEN** that request is served in degraded mode from the caller's own accounts only

#### Scenario: No own account while degraded
- **WHEN** `redis-kc` is unreachable and the caller has no own account serving the model, while a shared account has room
- **THEN** the response is HTTP 429 `keyconnect_no_room` with `x-keyconnect-origin: gateway` and `Retry-After` set to the earliest reset among the caller's own accounts

### Requirement: Replica not ready without the ledger
A LiteLLM replica's readiness check SHALL fail until its first in-memory copy is loaded from `redis-kc`, so a replica that starts while `redis-kc` is down gets no traffic. Once ready, it stays ready.
- **The check:** the plugin's internal `/ready`, on the readiness port setting (default 4001).
- **Who checks it:** the edge health-checks it actively, whatever proxy implements the edge.
- **`redis-kc`:** may be bundled or external, at the ledger Redis address setting.

When no eligible account remains because of the family or degraded rules, the strategy SHALL return HTTP 429 `keyconnect_no_room` with `Retry-After` set to the earliest reset among the eligible (same-family or own) accounts.

#### Scenario: Cold start with the ledger down
- **WHEN** a replica starts while `redis-kc` is unreachable
- **THEN** its readiness check fails and it receives no requests until `redis-kc` is reachable and the first copy is loaded

#### Scenario: Readiness on a custom port behind the operator's edge
- **WHEN** the readiness port setting is 4101 and the operator's Traefik edge health-checks each replica's `/ready` on 4101
- **THEN** a replica that has not loaded its first copy receives no requests from Traefik

### Requirement: Conversation key
The conversation key SHALL be, in order: the key recorded for a `previous_response_id` in KeyConnect's pin map (an unknown one is ignored for routing); a top-level `session_id`; `prompt_cache_key`; a client's session header (`session-id`, `session_id`, `x-opencode-session`, `x-session-affinity`, `x-claude-code-session-id`, `x-session-id`, `x-litellm-session-id`); the Anthropic `metadata.user_id` when it contains "session"; the session LiteLLM found or `metadata.session_id`, unless LiteLLM generated it or took it from `x-litellm-trace-id` or `x-parent-session-id`; else the API key and the first user message or `prompt`. A request with none of these SHALL be its own conversation. The strategy SHALL keep pins in the KeyConnect ledger. Which account a conversation starts on is defined by `share-requests`.

#### Scenario: Follow-up turn stays on its account
- **WHEN** a client sends a Responses request with the `previous_response_id` of a turn served by account A and A is still allowed for the caller
- **THEN** the request is routed to account A

#### Scenario: No explicit conversation key
- **WHEN** turn 2 of a conversation carries no `previous_response_id`, `prompt_cache_key`, session header or session in its metadata, has the same API key and the same first user message as turn 1, and turn 1 went to account A
- **THEN** turn 2 is routed to account A

#### Scenario: Unknown previous_response_id
- **WHEN** a request to a provider with a Responses API carries a `previous_response_id` that is not in KeyConnect's pin map and a `prompt_cache_key` pinned to account B
- **THEN** the request is routed to account B

#### Scenario: Request ids are not conversations
- **WHEN** a client sends a new `x-client-request-id` on every turn and no other id
- **THEN** both turns have the same conversation key, from the API key and the first user message

#### Scenario: Subagent of opencode
- **WHEN** a request carries `x-parent-session-id` "parent-0001", with or without `x-session-id` "child-0001"
- **THEN** its conversation key does not come from "parent-0001"

#### Scenario: Trace header beside a session header
- **WHEN** Claude Code sends `x-claude-code-session-id` and a new `x-litellm-trace-id` on every turn
- **THEN** both turns have the same conversation key

#### Scenario: User id without a session
- **WHEN** an Anthropic SDK client sends `metadata.user_id` "anna" on two conversations with different first messages
- **THEN** they have two conversation keys

### Requirement: Pins are scoped and re-validated
A pin SHALL last 1 hour and be scoped to the caller's API key. A pinned conversation SHALL keep its account while the account has any room for the caller; the taper and the owner's limit MUST NOT move it. The strategy SHALL drop the pin when the account reaches its hard limit, cools down, the gift ends or the caller changes group. The next turn then moves; a signature rejection is returned. The "sticky" KPI counts kept pins.

#### Scenario: Pins cannot be steered across keys
- **WHEN** a client with a different API key sends the same session id as another user's conversation
- **THEN** its routing is not decided by the other user's pin

#### Scenario: Pin dropped when the gift ends
- **WHEN** a conversation is pinned to a gifted account and the gift ends
- **THEN** the next turn is routed fresh by the strategy and the pin is removed

#### Scenario: Taper does not move a conversation
- **WHEN** a conversation is pinned to account A and A passes the owner's limit for new conversations but still has room in its window
- **THEN** the next turn stays on account A and counts as a kept pin

#### Scenario: Hard limit moves a conversation
- **WHEN** account A reaches its hard limit and the conversation's next turn arrives
- **THEN** the turn is routed to another account of the same family and, if the provider rejects the replayed signature, the provider's error is returned

#### Scenario: Pin expires
- **WHEN** a pinned conversation sends its next turn 61 minutes after the previous one
- **THEN** the request is routed fresh

### Requirement: Failover keeps signatures valid
A conversation SHALL move only to another account of the same provider family serving the same model. Provider family is the provider that bills the account (Anthropic, OpenAI, Google, GitHub Copilot, Moonshot, Z.ai and so on). After the first byte is sent the client MUST receive the error (in the dialect's error shape when streaming). Thinking signatures MUST NOT be stripped to make a move succeed.

#### Scenario: Failure after the first byte
- **WHEN** account A fails after 3 stream events were sent to the client
- **THEN** the client receives a stream error and no retry is made

#### Scenario: No cross-family move
- **WHEN** a Claude conversation's account is in cooldown and the only other source with room serves the model through GitHub Copilot
- **THEN** the conversation is not moved there
- **AND** the response is HTTP 429 `keyconnect_no_room` with `Retry-After` set to the earliest reset among the caller's Claude accounts

### Requirement: Gateway retry only with strategy re-invocation
If a spike shows LiteLLM re-invokes the KeyConnect strategy on retry with the failed deployment excluded, `num_retries` SHALL be 1 for a provider 401 after refresh, 429 or 5xx, before the first byte only. When the connection ended without a byte of an answer, the retry SHALL go to the same account once, which is not closed for it. Otherwise `num_retries` SHALL be 0: the provider error goes to the client and the next request routes elsewhere because the ledger cooldown is set.

#### Scenario: Retry enabled
- **WHEN** retry is enabled and Claude account A returns HTTP 500 before any byte is streamed while Claude account B in the caller's queue serves the same model
- **THEN** the request is retried once on account B

#### Scenario: Retry disabled
- **WHEN** retry is disabled and Claude account A returns HTTP 500 before any byte is streamed
- **THEN** the client receives the provider error
- **AND** the caller's next request is routed to another account because A is in cooldown

#### Scenario: Provider closed an idle connection
- **WHEN** the connection to the only account's provider drops as the request goes out, and works right after
- **THEN** the client receives the answer and the account has no cooldown

#### Scenario: Connection drops twice
- **WHEN** it drops again on the second try
- **THEN** the client receives the provider error and the account backs off as after a 5xx

### Requirement: Model-conditional queue errors
The strategy SHALL use the first queue item that can serve the requested model and has room. The accounts that can serve are those of the caller's home group and the accounts behind gifts the caller received (ask-only groups). If none serves the model, it SHALL return HTTP 404 `keyconnect_model_not_available`. If accounts exist but none has room, and this request reached no provider (else see "Provider refusal answered when every account refused"), it SHALL return HTTP 429 with type `keyconnect_no_room` and `Retry-After` set to the earliest reset, in the error format of the request's dialect.

#### Scenario: Model not served in the group
- **WHEN** a caller requests `gemini/gemini-2.5-pro` and no account in the caller's group serves it, and no gift the caller received does
- **THEN** the response is HTTP 404 with error code `keyconnect_model_not_available`

#### Scenario: No room
- **WHEN** every account serving the model is closed for the caller and the earliest reset is in 1200 seconds
- **THEN** the response is HTTP 429 with type `keyconnect_no_room` and `Retry-After: 1200`
- **AND** the body is a valid error for Responses, Chat Completions or Messages, matching the request's endpoint

#### Scenario: Room in a few seconds
- **WHEN** no account has room and the earliest one opens in 40 seconds
- **THEN** the 429 is answered within 4 seconds, not after waiting for the opening

#### Scenario: Served by a gift from another group
- **WHEN** Ana's home group has no account serving `gpt-5` and her queue holds a gift on Kenji's "GPT Team" from her ask-only group "design"
- **THEN** the request is routed to "GPT Team" within the gift

### Requirement: Error origin decides cooldowns
Every KeyConnect refusal SHALL carry an error `type` starting with `keyconnect_` and the header `x-keyconnect-origin: gateway`. LiteLLM's own key limit rejections SHALL be classified as origin `litellm`. Only an upstream provider response MAY set a ledger cooldown. KeyConnect refusals SHALL be counted as a separate KPI class (see `usage-kpis`).

#### Scenario: No-room rejection
- **WHEN** KeyConnect returns `keyconnect_no_room` to a caller
- **THEN** the response carries `x-keyconnect-origin: gateway`, no account enters cooldown and the request is counted in the KeyConnect refusal class

#### Scenario: Key limit rejection
- **WHEN** LiteLLM rejects a key's 9th parallel request with HTTP 429
- **THEN** the failure is classified as origin `litellm` and no account enters cooldown

### Requirement: Cooldown rules
After a provider 429 with a reset (header or usage endpoint) the account SHALL cool down until that reset, clamped to 31 days with longer values logged as anomalies. A 429 without a reset SHALL cool down 60 seconds, doubling up to 15 minutes. A 5xx or timeout (120 s to first byte or 600 s total) SHALL back off 30 seconds, doubling up to 5 minutes. 429 and 5xx streaks use separate counters, each reset by the account's first success or a quiet period equal to its cap. Cooldowns live in the ledger.

#### Scenario: 429 with a reset
- **WHEN** a Claude account returns 429 with a reset 50 minutes away
- **THEN** the account is not routed to for 50 minutes and later requests go to the next source with room

#### Scenario: Repeated 429 without a reset
- **WHEN** an account returns 429 without a reset three times in a row
- **THEN** its cooldowns are 60, 120 and 240 seconds

#### Scenario: Repeated timeouts
- **WHEN** an account times out four times in a row
- **THEN** its backoffs are 30, 60, 120 and 240 seconds, never above 300 seconds

#### Scenario: First-byte timeout
- **WHEN** an account sends no first byte within 120 seconds
- **THEN** the request counts as a timeout and the account backs off 30 seconds

#### Scenario: Total timeout
- **WHEN** a stream from an account is still running 600 seconds after the request started
- **THEN** the request counts as a timeout and the account backs off

#### Scenario: Success resets the streak
- **WHEN** an account had two 429s without a reset, then a success, then another 429 without a reset
- **THEN** the last cooldown is 60 seconds

#### Scenario: Quiet period resets the streak
- **WHEN** an account's last 5xx was more than 5 minutes ago and it returns another 5xx
- **THEN** the backoff is 30 seconds

#### Scenario: Separate streaks
- **WHEN** an account returns two 5xx responses and then a 429 without a reset
- **THEN** the 429 cooldown is 60 seconds

### Requirement: Claude Code compat for Claude subscriptions
Claude Code compat, on by default, SHALL apply only to Claude subscription deployments (`anthropic`, OAuth `sk-ant-oat` token), never to Anthropic API-key or Z.ai ones. It SHALL insert the identity line as a separate first system block before the unchanged client system prompt, in every dialect, and send `user-agent: claude-cli/<version> (external, cli)`, `x-app: cli` and the `claude-code-20250219` beta, merged with the other betas without duplicates.

#### Scenario: pi request on a Claude Max account
- **WHEN** pi sends a request with system prompt "Be brief." for `claude-haiku-5-5` in any dialect and it is routed to a Claude Max account
- **THEN** the upstream system blocks are the identity line, then "Be brief."
- **AND** the upstream headers carry `user-agent: claude-cli/<version> (external, cli)`, `x-app: cli` and an `anthropic-beta` holding `oauth-2025-04-20` and `claude-code-20250219` once each

#### Scenario: Anthropic API-key account
- **WHEN** a pi request is routed to an Anthropic API-key account
- **THEN** no identity block, `claude-cli` user agent, `x-app` header or `claude-code-20250219` beta is added

### Requirement: Claude Code compat skips Claude Code
Claude Code compat MUST leave a request unchanged when it already comes from Claude Code (client user agent `claude-cli/*`, or the identity block already first), and a compat failure MUST NOT block the request. The identity block MUST NOT carry a cache breakpoint of its own.

#### Scenario: Claude Code itself
- **WHEN** Claude Code (user agent `claude-cli/2.1.327`) sends a recorded Messages request routed to a Claude Max account
- **THEN** the upstream body is the recorded body, with no second identity block and no duplicated beta

### Requirement: Claude Code compat config
Compat settings SHALL live in `compat.claudeCode` of the git-managed config file: `enabled` (default true), `identity`, `version` (set by hand) and optional `headers`. keyconnect-api SHALL validate them at load (no CR/LF, no `authorization` or `x-api-key`, betas only additive); an invalid section is refused with an error log and the last valid settings stay. A valid change SHALL apply without reconnecting accounts or restarting LiteLLM.

#### Scenario: Invalid compat config
- **WHEN** the admin sets `compat.claudeCode.headers` to `{authorization: "Bearer x"}` or a value containing a line break
- **THEN** keyconnect-api logs an error naming the field and the last valid settings stay in force

### Requirement: Per-model provider refusals
A provider 429 on a Claude subscription account without `anthropic-ratelimit-unified-*` headers, or with the unified status still `allowed` and no window fully used, SHALL be a refusal of that model: only that (account, model) SHALL cool down, 30 seconds doubling up to 5 minutes (a `Retry-After` clamped to 5 minutes), and the account keeps serving other models. A unified status `rejected` or a utilization of at least 1 SHALL cool down the whole account ("Cooldown rules").

#### Scenario: One model refused
- **WHEN** a Claude Max account answers `claude-haiku-5-5` with 429 `rate_limit_error` "Error" and no unified headers
- **THEN** only (account, `claude-haiku-5-5`) cools down for 30 seconds
- **AND** a following `claude-haiku-4-5` request on the account succeeds

#### Scenario: Window exhausted
- **WHEN** a Claude Max account answers 429 with `anthropic-ratelimit-unified-status: rejected` and a reset 50 minutes away
- **THEN** the whole account cools down for 50 minutes

### Requirement: Provider refusal answered when every account refused
When every candidate account refused the model, the client SHALL receive the provider's own status, error type and message in its dialect, secrets scrubbed, never `keyconnect_no_room` or a replaced or redacted message, with a `Retry-After` up to the earliest end of the model's cooldowns. When a request reached at least one provider, every attempt failed and no account is left, the client SHALL likewise receive the last provider error instead of `keyconnect_no_room`, with `Retry-After` set to the earliest opening when one is known. The message SHALL NOT hold the account's key, another credential, an organisation id or an email address. The scrubbed provider message SHALL be logged for operators.

#### Scenario: Only account refused the model
- **WHEN** the only Claude Max account serving `claude-haiku-5-5` answers 429 `rate_limit_error` "Error" without unified headers
- **THEN** the client receives 429 with type `rate_limit_error` and message "Error"
- **AND** a `claude-haiku-5-5` request within 30 seconds gets the same 429 with a `Retry-After` and no upstream call

#### Scenario: Overloaded provider
- **WHEN** the only account serving `claude-sonnet-5-5` answers 529 `overloaded_error` "Overloaded" on every attempt
- **THEN** a Messages client receives 529 and a Responses or Chat client 503, with the message "Overloaded"

#### Scenario: Credit used up
- **WHEN** the only OpenAI account answers 429 `insufficient_quota`
- **THEN** the client receives 429 with the provider's message about its quota

#### Scenario: Provider can't be reached
- **WHEN** the connection to the only account's provider is refused
- **THEN** the client receives a 500 saying the provider can't be connected to, without its address, and the account cools down like after a 5xx

#### Scenario: Provider asks to wait
- **WHEN** the only account answers 429 with `Retry-After: 20`
- **THEN** the client receives the 429 with a `Retry-After` within 6 seconds, not after 20

#### Scenario: No account was asked
- **WHEN** every account is closed before any provider is called
- **THEN** the client receives 429 `keyconnect_no_room`

### Requirement: Auth failures refresh once
On a provider 401 the gateway SHALL ask keyconnect-api to refresh the account's token once, at most one refresh per account per 60 seconds. A 403 MUST NOT trigger a refresh; it is a provider refusal and is returned. The request is retried only when gateway retry is enabled; otherwise the error goes to the client. Only a refresh rejected with an `invalid_grant`-class error SHALL mark the account "needs login" (see `subscription-accounts`).

#### Scenario: Expired token with retry enabled
- **WHEN** retry is enabled, a provider returns 401 and the refresh succeeds
- **THEN** the request is retried once with the new token before any byte is sent to the client

#### Scenario: Expired token with retry disabled
- **WHEN** retry is disabled, a provider returns 401 and the refresh succeeds
- **THEN** the client receives the 401 and its next request uses the new token

#### Scenario: Refresh rejected
- **WHEN** the refresh after a 401 fails with `invalid_grant`
- **THEN** the account is marked "needs login" and the request fails before the first byte

#### Scenario: Provider 403
- **WHEN** a provider answers HTTP 403 with "model not available in your region"
- **THEN** no refresh is requested and the client receives the 403 with the provider's message

#### Scenario: Refresh rate limit
- **WHEN** account A gets a second 401 30 seconds after a refresh was requested for it
- **THEN** no new refresh is requested and the 401 goes to the client

### Requirement: No synchronous refresh on the request path
The strategy SHALL skip an account whose access token is past expiry, ask keyconnect-api asynchronously to refresh it and route the request to the next source. When no other source has room, the strategy SHALL wait for the requested refresh, at most 10 seconds, and decide again. An account SHALL be unroutable and labelled "refresh failing" after 3 refresh failures with 15 minutes since the first, or when its access token expired while refresh is failing, whichever comes first.

#### Scenario: Expired token on first use
- **WHEN** a request would use account A whose access token expired 2 minutes ago and account B of the same family has room
- **THEN** the request is routed to account B without waiting and a refresh of A is requested asynchronously

#### Scenario: Expired token, no other source
- **WHEN** a request's only routable account A has an access token that expired 2 hours ago
- **THEN** a refresh of A is requested, the strategy waits for the new token (at most 10 seconds) and routes the request to A

#### Scenario: Refresh failing
- **WHEN** account A's refresh has failed 3 times and the first failure was 15 minutes ago
- **THEN** account A is not routed to and is labelled "refresh failing"

#### Scenario: Token expires while refresh fails
- **WHEN** account A's refresh failed once 4 minutes ago and its access token now expires
- **THEN** account A is labelled "refresh failing" and is not routed to

### Requirement: Virtual keys instead of custom auth
API keys SHALL be authenticated by LiteLLM's own virtual keys, so the LiteLLM admin site keeps working. The gateway MUST NOT replace LiteLLM authentication with a custom auth hook. Key creation and mapping to people are defined by `identity`.

#### Scenario: Request with a KeyConnect API key
- **WHEN** a client calls `/v1/responses` with a valid KeyConnect API key
- **THEN** LiteLLM authenticates it as a virtual key

### Requirement: Request events recorded by KeyConnect
The success and failure hooks SHALL write one event per request to a Redis stream in `redis-kc`, bounded to 24 hours. keyconnect-api SHALL consume it into the `request_events` table defined by `usage-kpis`; while keyconnect-api is down events wait in the stream, and events dropped beyond 24 hours SHALL be counted and alerted. LiteLLM spend logs MUST be used only for a cost cross-check.

#### Scenario: Request recorded
- **WHEN** a request through account A succeeds
- **THEN** a `request_events` row records the person, the group at request time, account A, the model, tokens and cost

#### Scenario: keyconnect-api down for an hour
- **WHEN** keyconnect-api is stopped for 60 minutes while 500 requests succeed
- **THEN** the 500 events wait in the stream and all 500 rows appear in `request_events` after keyconnect-api restarts

### Requirement: Database ownership
Each Postgres database SHALL be owned by its own service (LiteLLM, KeyConnect, Keycloak). keyconnect-api SHALL have a read-only role on LiteLLM's spend tables only, used for the cost cross-check.

#### Scenario: keyconnect-api writes to LiteLLM tables
- **WHEN** keyconnect-api's database role tries to update a row in LiteLLM's key table
- **THEN** Postgres refuses the statement

### Requirement: Key format
API keys SHALL use LiteLLM's virtual key format with the `sk-kc-` prefix, requested as a custom key value (spike 2.12: the pinned LiteLLM version accepts it). A key value SHALL be checked free with `/key/info` before it is created, because LiteLLM silently keeps an existing key.

#### Scenario: Key created with the KeyConnect prefix
- **WHEN** a user creates an API key
- **THEN** the key starts with `sk-kc-`

### Requirement: Revocation within 60 seconds on every replica
Revoking a key SHALL block it in LiteLLM with `/key/block` at once and bust LiteLLM's key cache on every replica, so the key stops working within 60 seconds on every LiteLLM replica. The key is deleted in LiteLLM in the background afterwards; a slow or failed delete does not delay the revocation.

#### Scenario: Revoked key across replicas
- **WHEN** a key is revoked while two LiteLLM replicas have it cached
- **THEN** within 60 seconds requests with that key are rejected with HTTP 401 on both replicas

#### Scenario: Slow key delete does not delay revocation
- **WHEN** a key is revoked while LiteLLM's `/key/delete` for it takes 90 seconds
- **THEN** the revocation answers at once after the block, requests with the key are rejected with HTTP 401 on both replicas within 60 seconds, and the key is deleted in LiteLLM once the delete finishes

### Requirement: Key suspension through key block
A suspended key SHALL be blocked with LiteLLM `/key/block` and unblocked with `/key/unblock` on restore, taking effect within 60 seconds on every replica (verified by spike 2.12 and the key management contract tests). A user back in exactly one group gets keys unblocked; gifts and asks do not come back.

#### Scenario: User leaves every group
- **WHEN** Ben is removed from his only group and has 2 keys
- **THEN** both keys are blocked through `/key/block` and rejected on every replica within 60 seconds

#### Scenario: User back in one group
- **WHEN** Ben is added back to exactly one group
- **THEN** his 2 keys are unblocked and his earlier gifts and asks stay ended

### Requirement: Key moves to a new team
When a key owner's group changes, keyconnect-api SHALL move the key with `/key/update` setting the new `team_id`, keeping its secret (verified by spike 2.12 and the key management contract tests). If the update fails, the error is logged and the next sync retries the move.

#### Scenario: Group move
- **WHEN** Ben moves from group "platform" to group "research"
- **THEN** each of Ben's keys is updated through `/key/update` with the team id of "research" and keeps working

### Requirement: Default virtual key limits
Every KeyConnect virtual key SHALL be created with an RPM limit of 120 and a maximum of 8 parallel requests, enforced by LiteLLM key limits on top of the plan concurrency defined by `quota`.

#### Scenario: Ninth parallel request
- **WHEN** a key has 8 requests in flight and sends a 9th
- **THEN** LiteLLM rejects the 9th request with HTTP 429

### Requirement: LiteLLM state changed only through its management API
keyconnect-api SHALL create, update and delete LiteLLM deployments, keys and teams only through LiteLLM's management endpoints (for example `/model/new`, `/model/update`, `/model/delete`) over the internal compose network, without restarting LiteLLM. Account metadata and reconciliation are defined by `litellm-admin`.

#### Scenario: New account becomes routable without restart
- **WHEN** keyconnect-api adds an account through `/model/new`
- **THEN** requests can route to the new account without a LiteLLM restart

### Requirement: Token propagation to every replica
After a token refresh keyconnect-api SHALL write only the changed `api_key` and `kc_token_expires` in one `/model/update` call; LiteLLM stores it encrypted with its salt key. Because refresh runs at 80% of the access token's lifetime, the old token stays valid at the provider while the new one reaches every replica, and KeyConnect MUST NOT wait for replicas to report a credential version. Pins and cooldowns stay in the KeyConnect ledger so a router rebuild does not lose them.

#### Scenario: Update reaches all replicas
- **WHEN** keyconnect-api writes a refreshed Claude token 6 hours 24 minutes into an 8-hour lifetime and there are two LiteLLM replicas
- **THEN** a replica that has not yet picked up the new token keeps calling Claude with the old one, which stays valid for the remaining 1 hour 36 minutes
- **AND** keyconnect-api reads no credential version from either replica

#### Scenario: Pins survive the update
- **WHEN** `/model/update` rebuilds the router for an account with 3 pinned conversations
- **THEN** the 3 pins and any cooldown on the account still apply afterwards

#### Scenario: Key stored encrypted
- **WHEN** keyconnect-api writes a deployment `api_key` through `/model/new` or `/model/update` on LiteLLM v1.109.1
- **THEN** LiteLLM's database holds `litellm_params.api_key` encrypted with the salt key, not in plain text

### Requirement: Decrypted key exposure spike
A spike SHALL check whether the LiteLLM admin site or `/model/info` reveals a deployment's decrypted `api_key`, and record the result in `docs/research/`. Either way the admin hosts stay behind the auth gate with a second factor (see `litellm-admin`).

#### Scenario: Key shown to admins
- **WHEN** the spike finds that `/model/info` returns the decrypted Claude token to an admin session
- **THEN** the finding is recorded and only `keyconnect-admin` users with a second factor can reach `/model/info`

### Requirement: Subscription tokens supplied by keyconnect-api
Subscription credentials SHALL reach LiteLLM only as deployment keys written by keyconnect-api (provider logins defined by `subscription-accounts`). Claude Pro/Max MUST use LiteLLM's built-in Anthropic provider with the OAuth token. LiteLLM file-based or built-in token refresh and exchange (such as the ChatGPT local auth file or LiteLLM's Copilot token exchange) MUST NOT be used.

#### Scenario: Claude subscription routed natively
- **WHEN** a Claude Pro/Max account is connected
- **THEN** it is an `anthropic/*` deployment whose key is the account's `sk-ant-oat` token kept fresh by keyconnect-api

#### Scenario: No competing token refresh
- **WHEN** a ChatGPT subscription account is used
- **THEN** LiteLLM reads its token from the deployment written by keyconnect-api, not from a local auth file
- **AND** no LiteLLM component refreshes that token on its own

#### Scenario: Copilot token exchanged by keyconnect-api
- **WHEN** a Copilot account is used
- **THEN** the deployment key is the short-lived Copilot token written by keyconnect-api and LiteLLM performs no Copilot token exchange

### Requirement: ChatGPT and Copilot deployment fallback
ChatGPT and Copilot accounts SHALL use LiteLLM's `chatgpt/` and `github_copilot/` providers with the token as the deployment `api_key` only if a spike shows those providers accept it without their own authenticators. Otherwise the account MUST be an OpenAI-compatible deployment with the required headers as deployment `extra_headers`, or a `CustomLLM` provider.

#### Scenario: Injected token not accepted
- **WHEN** the spike shows the `github_copilot/` provider ignores a deployment `api_key` and runs its own authenticator
- **THEN** Copilot accounts are written as OpenAI-compatible deployments carrying the Copilot token and required headers

### Requirement: Claude requests carry no added client identity
For Claude subscription accounts the gateway SHALL only supply the OAuth token. KeyConnect MUST NOT add a client identity, system prompt, tool renaming or headers; headers that LiteLLM's own Anthropic provider adds, such as the OAuth beta header, are allowed. A provider rejection SHALL be passed to the client unchanged (see `protocol-conformance`).

#### Scenario: Request shape on a Claude subscription
- **WHEN** a pi request is routed to a Claude Max account
- **THEN** the upstream request differs from pi's request only by the OAuth token and the headers LiteLLM's Anthropic provider adds

### Requirement: Custom provider only where LiteLLM lacks one
A custom LiteLLM provider SHALL be added only for a subscription provider LiteLLM cannot call natively with a token written by keyconnect-api, and it MUST be installed through LiteLLM's public custom provider extension point.

#### Scenario: Provider supported by LiteLLM
- **WHEN** a subscription provider is already supported by a LiteLLM provider that accepts the deployment token
- **THEN** its accounts use that LiteLLM provider and no custom provider is registered for it

### Requirement: Model map base extracted from the pinned image
A one-shot `model-map-init` job SHALL extract `model_prices_and_context_window_backup.json` from the pinned LiteLLM image into a volume keyed by the LiteLLM digest. keyconnect-api SHALL overlay the catalog on it and serve the result at `LITELLM_MODEL_COST_MAP_URL`.

#### Scenario: New LiteLLM digest
- **WHEN** the stack starts with a LiteLLM digest not seen before
- **THEN** `model-map-init` writes that digest's bundled map to a new volume path before keyconnect-api serves the map

### Requirement: LiteLLM starts only with the served map
The served map SHALL carry a sentinel entry `kc_map_version`. The plugin MUST assert at startup that the loaded map contains it and raise if it is missing, so LiteLLM fails to boot rather than run on another map. LiteLLM MUST NOT pull model data from GitHub. keyconnect-api health MUST NOT depend on LiteLLM.

#### Scenario: Served map absent
- **WHEN** keyconnect-api returns no model map at `LITELLM_MODEL_COST_MAP_URL` and LiteLLM loads its bundled map instead
- **THEN** the plugin finds no `kc_map_version` entry, raises, and LiteLLM does not start
- **AND** the log says the served model map is missing

#### Scenario: No GitHub model data
- **WHEN** the gateway starts or reloads its model map
- **THEN** no request is made to GitHub for model data

#### Scenario: keyconnect-api healthy without LiteLLM
- **WHEN** every LiteLLM container is stopped
- **THEN** keyconnect-api `/healthz` still reports healthy

### Requirement: Model map reload reaches every replica
LiteLLM SHALL run one worker per container. After each catalog change keyconnect-api SHALL call `/reload/model_cost_map` on every LiteLLM replica, discovered through compose DNS, and verify that each reports the new `kc_map_version`. A replica that does not SHALL be retried 3 times 10 seconds apart, then raise an operator alert; the next reconcile retries. A replica refusing connections raises no alert but SHALL be re-checked every 15 seconds for up to 10 minutes and reloaded once it answers, because a booting LiteLLM loads the map before it listens and can miss a map that went live in between.

#### Scenario: Reload reaches every replica
- **WHEN** the catalog adds a model and there are two LiteLLM replicas
- **THEN** keyconnect-api reloads both and both report the new `kc_map_version`, context window and price

#### Scenario: Replica not updated
- **WHEN** one replica still reports the old `kc_map_version` after the reload
- **THEN** keyconnect-api retries the reload on that replica and logs the failure

#### Scenario: Replica never updates
- **WHEN** a replica still reports the old `kc_map_version` after 3 retries 10 seconds apart
- **THEN** keyconnect-api raises an operator alert for reconcile drift and the next reconcile retries the reload

#### Scenario: Replica booting during the reload
- **WHEN** a replica loaded the previous map while booting and was not yet listening when the new map went live
- **THEN** keyconnect-api re-checks it every 15 seconds, reloads it once it answers, and raises no alert

### Requirement: Hourly catalog from models.dev
keyconnect-api SHALL fetch `https://models.dev/api.json` hourly. OpenRouter's model list SHALL be used only to fill gaps, never to override models.dev prices. On any validation failure keyconnect-api MUST keep the last good copy and log the failure.

#### Scenario: Gap filled from OpenRouter
- **WHEN** a model is routable but absent from models.dev and present in OpenRouter's list
- **THEN** its metadata is taken from OpenRouter

### Requirement: Provider data with the catalog
`model-map-init` SHALL write the pinned LiteLLM's provider list (chat flag, default base, key variable, credential fields) next to the base map, read with the network blocked. Each accepted models.dev download SHALL keep its provider data (name, env, api, doc). keyconnect-api SHALL regenerate provider definitions from both at startup and after every catalog run.

#### Scenario: Provider list beside the base map
- **WHEN** `model-map-init` runs on the pinned LiteLLM image
- **THEN** `<digest>/providers.json` exists before `current.json` names the digest, and no network call or LiteLLM environment check was made

#### Scenario: models.dev provider data kept
- **WHEN** a models.dev download is accepted
- **THEN** a `md-providers` catalog version holds its provider names, key variables and API URLs, and the generated definitions are refreshed

### Requirement: Catalog download validation
A catalog download SHALL be rejected when it exceeds 50,000,000 bytes, takes longer than 30 seconds, redirects off-host, is not valid JSON or fails the expected schema. Compared with the last accepted models.dev copy, the whole copy SHALL be rejected when more than 10% of its models disappear or more than 25% of entries change price or context.

#### Scenario: Invalid catalog download
- **WHEN** the hourly models.dev download is not valid JSON
- **THEN** the served model map stays at the last good copy and the failure is logged

#### Scenario: Mass disappearance
- **WHEN** a download is missing 12% of the models in the last accepted models.dev copy
- **THEN** the download is rejected and the last good copy is kept

#### Scenario: Size at the cap
- **WHEN** a valid download is exactly 50,000,000 bytes
- **THEN** it is accepted, and a download of 50,000,001 bytes is aborted and rejected

### Requirement: Catalog first run and operator override
With no accepted copy yet, a download SHALL be accepted when it is schema-valid and lists at least 1000 models. An operator MAY set `catalog.acceptNext: true` in configuration committed through git to accept the next download despite the change thresholds; the flag SHALL be used once and logged. Until a copy is accepted, keyconnect-api SHALL serve the digest's base map with the `kc_map_version` sentinel so LiteLLM boots, retry the download hourly and alert the operator.

#### Scenario: First run
- **WHEN** a new deployment downloads a schema-valid catalog with 3200 models
- **THEN** the copy is accepted as the baseline

#### Scenario: First download rejected
- **WHEN** a new deployment's first download is schema-valid but lists 999 models
- **THEN** the download is rejected, keyconnect-api serves the base map with the `kc_map_version` sentinel, LiteLLM starts, the operator is alerted and the download is retried an hour later

#### Scenario: Operator accepts a large change
- **WHEN** `catalog.acceptNext` is true and the next download changes 30% of prices
- **THEN** the download is accepted, the acceptance is logged and later downloads use the normal thresholds

### Requirement: Catalog field bounds
Each catalog field SHALL be checked against bounds: price at least 0 (0 means free) and below 1000 USD per million tokens, context window and max output at most 10,000,000 tokens. A field that fails keeps its last good value. A price or context change above 50% for an existing model SHALL be applied and logged as a catalog event.

#### Scenario: Out-of-range price
- **WHEN** a download lists an input price of 5000 USD per million tokens for a known model
- **THEN** that model keeps its last good input price and the rest of the download is applied

#### Scenario: Free model
- **WHEN** a download lists a new model with an input price of 0
- **THEN** the model is served with an input price of 0

#### Scenario: Large price change
- **WHEN** a model's input price changes from 3 to 6 USD per million tokens
- **THEN** the new price is applied and a catalog event records the old and new value

### Requirement: Catalog merge rule
The served map SHALL convert models.dev data to LiteLLM's schema (per-million prices to per-token, limits, capability flags, provider ids). models.dev SHALL win for base price, context, max output and capability flags. LiteLLM-only fields (long-context price tiers, cache prices) MUST be kept. When models.dev changes a base price of a model with LiteLLM tiered prices, the tiers are kept and the change is logged for review.

#### Scenario: Price conversion
- **WHEN** models.dev lists an input price of 3 USD per million tokens
- **THEN** the served map lists an input cost of 0.000003 USD per token

#### Scenario: LiteLLM-only details kept
- **WHEN** the bundled map has a long-context price tier that models.dev does not describe
- **THEN** the served map still contains that tier

#### Scenario: Base price change on a tiered model
- **WHEN** models.dev changes the base input price of a model that has LiteLLM long-context tiers
- **THEN** the base price is updated, the tiers are unchanged and a review log entry is written

### Requirement: Served entries listed under the provider that serves them
A served-map entry SHALL list under a provider's wildcard only when that provider serves it: a new entry carries its key's provider (bundled keys keep LiteLLM's) and is also served under LiteLLM's id when the models.dev id differs; `:batch` ids and models without text output MUST NOT be served; OpenRouter gaps take the provider's spelling and, like alias entries of gaps or of a backend LiteLLM catalogues, carry no provider.

#### Scenario: Reseller copies stay with the reseller
- **WHEN** models.dev lists `claude-sonnet-4-5` under `anthropic`, `azure`, `302ai` and `llmgateway` (as `anthropic/claude-sonnet-4-5`) and LiteLLM's bundled map has `claude-sonnet-4-5` as an `anthropic` model
- **THEN** `azure/claude-sonnet-4-5`, `302ai/claude-sonnet-4-5` and `llmgateway/anthropic/claude-sonnet-4-5` carry `azure`, `302ai` and `llmgateway`, and only `anthropic/claude-sonnet-4-5` and the bundled entry carry `anthropic`

#### Scenario: OpenRouter spellings and variants
- **WHEN** OpenRouter lists `anthropic/claude-sonnet-4.5`, `anthropic/claude-sonnet-4.5:batch`, `anthropic/claude-opus-4.1` and `openai/gpt-4.5-preview`, and models.dev lists `anthropic/claude-sonnet-4-5` only
- **THEN** the served map has `anthropic/claude-opus-4-1` (gap, Anthropic's spelling) and `openai/gpt-4.5-preview` (OpenAI's ids use dots), both priced and without `litellm_provider`, and no `anthropic/claude-sonnet-4.5`, no id with `:`

#### Scenario: models.dev provider under LiteLLM's id
- **WHEN** models.dev lists a new `google/gemini-3-pro`, `moonshotai/kimi-k2` and `togetherai/llama-5`, and LiteLLM's bundled map already has `together_ai/llama-4`
- **THEN** `gemini/gemini-3-pro`, `moonshot/kimi-k2` and `together_ai/llama-5` are served with LiteLLM's ids, so a generated `gemini/*`, `moonshot/*` or `together_ai/*` account lists them without a LiteLLM release
- **AND** `google/gemini-3-pro` keeps `google` (the KeyConnect family) and the bundled `together_ai/llama-4` is unchanged
- **AND** every provider definition's models.dev provider maps to a LiteLLM provider id (a drift check flags an unmapped one)

#### Scenario: Models without text output not served
- **WHEN** models.dev lists `gemini-2.5-flash-preview-tts` (audio output) and `gemini-2.5-flash-image` (image and text output), and OpenRouter an image-only model
- **THEN** the speech and image-only models are not in the served map and the image-and-text model is

#### Scenario: Account wildcard lists only its provider's models
- **WHEN** a Claude account's `anthropic/*` deployment is expanded by LiteLLM (`/model/info`) on a catalog whose Anthropic models equal the account's model list
- **THEN** the expansion equals the account's `kc_models`
- **AND** an OpenAI, ChatGPT, Gemini, DeepSeek, Mistral, OpenRouter or generated-provider wildcard expands to its own provider's models only

#### Scenario: Alias entry of a catalogued backend
- **WHEN** Z.ai GLM is served through `anthropic/*` and Kimi through `openai/*`
- **THEN** `anthropic/glm-4.6` and `openai/kimi-k2` carry no `litellm_provider`, LiteLLM's cost and capability lookups still find them, and neither lists under `anthropic/*` or `openai/*`
- **AND** `kc_gemini_code_assist/<model>` (a backend LiteLLM has no catalog for) carries `kc_gemini_code_assist`

### Requirement: New models usable within the hour
Each account SHALL stay one wildcard deployment per provider (for example `anthropic/*`), so a new model id routes without a LiteLLM release. A routable model missing from every source SHALL still work; the success hook SHALL record its cost in `request_events` at the price of the highest-priced sibling of the same provider family, marked as an estimate, without relying on LiteLLM spend.

#### Scenario: Newly released model
- **WHEN** a provider releases a model and models.dev lists it
- **THEN** within one hour the model routes through KeyConnect and its usage is costed

#### Scenario: Unknown model
- **WHEN** a user calls a model id the account can use but no catalog source lists
- **THEN** the request succeeds
- **AND** its `request_events` row carries the highest-priced sibling's price marked estimate, and its context window is reported as unknown

#### Scenario: Account in LiteLLM's model list
- **WHEN** an admin lists models in LiteLLM (`/model/info`)
- **THEN** each account is one wildcard row expanded to its provider's catalog models ("Served entries listed under the provider that serves them"), not to its own `kc_models`: LiteLLM's bundled entries of that provider are included (for Claude, ids such as `claude-mythos-preview` or dated ids the subscription may not serve); Z.ai (`anthropic/*`), Kimi and Copilot (`openai/*`) expand to their backend's catalog
- **AND** routing never depends on that expansion: the strategy enforces `kc_models`

### Requirement: Per-account model allow-list
keyconnect-api SHALL ask each provider's model list with the account's own token hourly, jittered, using ETags where supported. The allowed model ids SHALL be stored in KeyConnect state and in the deployment's `kc_models` model_info, and the routing strategy SHALL route only allowed models to the account.

#### Scenario: Account loses access to a model
- **WHEN** an account's provider model list no longer includes a model
- **THEN** after the next hourly check that account is no longer used for that model

### Requirement: Main-host /v1 allowlist
On the main host the proxy SHALL send exactly `POST /v1/responses`, `POST /v1/chat/completions`, `POST /v1/messages` to LiteLLM, and `POST /v1/messages/count_tokens`, `GET /v1/models` and `GET /v1/models/{id}` to keyconnect-api. Every other `/v1` path and method MUST answer HTTP 404. `count_tokens` MUST take no reservation. An encoded slash `%2F` SHALL be accepted only inside `/v1/models/{id}`, decoded to `/`, and rejected elsewhere.

#### Scenario: Out-of-scope endpoint
- **WHEN** a client sends `POST https://keyconnect.example.com/v1/files` with a valid API key
- **THEN** the response is HTTP 404 and LiteLLM never receives it

#### Scenario: Token counting
- **WHEN** Claude Code sends `POST /v1/messages/count_tokens` with a key of group A
- **THEN** keyconnect-api forwards it to an account of group A chosen by the routing rules, answers with the provider's count and makes no window reservation

#### Scenario: Token counting never uses another group's account
- **WHEN** group A has no account serving the requested Claude model and group B has one
- **THEN** `POST /v1/messages/count_tokens` with a key of group A answers HTTP 404 `keyconnect_model_not_available` and group B's account receives nothing

#### Scenario: Encoded slash in a model id
- **WHEN** a client sends `GET /v1/models/anthropic%2Fclaude-sonnet-4-5`
- **THEN** keyconnect-api receives the id `anthropic/claude-sonnet-4-5`

#### Scenario: Encoded slash elsewhere
- **WHEN** a client sends `POST /v1%2Fresponses`
- **THEN** the proxy rejects the request and LiteLLM never receives it

### Requirement: Per-user model list served by keyconnect-api
keyconnect-api SHALL validate the API key through LiteLLM `/key/info`, cached 15 seconds and busted on revoke and group move through Redis pub/sub to every keyconnect-api replica, and list provider-prefixed ids the caller's group can reach (through its accounts, or through a provider shared with all groups whose cap for the group is above 0) with context window, max output, prices (input, output, and cache read and cache write where the catalog has them, else null), reasoning support and input types from the served catalog, the model's conformance family key when known, and the recommended API. The recommended API SHALL be `chat_completions` for a model whose served-id prefix belongs to a conformance family listed for chat completions (see protocol-conformance; account types sharing a prefix are treated together) and `responses` otherwise. It SHALL answer in Anthropic list shape when the request carries `anthropic-version`, else in OpenAI shape.

#### Scenario: Model list follows the caller's accounts
- **WHEN** a user calls `GET /v1/models` with their API key
- **THEN** the response lists only models reachable through accounts their group can use, such as `anthropic/claude-sonnet-4-5`
- **AND** each entry includes context window, max output, prices (cache read and cache write null when the catalog has none), reasoning support, input types and the recommended API

#### Scenario: Only a shared provider
- **WHEN** the group has no account of its own and a provider is shared with all groups with a cap above 0 for it
- **THEN** `GET /v1/models` lists that provider's models

#### Scenario: Revoked key
- **WHEN** `GET /v1/models` is called right after the key was revoked
- **THEN** the response is HTTP 401

#### Scenario: Revoked key on another replica
- **WHEN** a key cached on keyconnect-api replica 2 is revoked through replica 1
- **THEN** replica 2 drops its cache entry on the pub/sub message and answers `GET /v1/models` with HTTP 401

#### Scenario: Anthropic client
- **WHEN** `GET /v1/models` carries the header `anthropic-version: 2023-06-01`
- **THEN** the response is in Anthropic's model list shape

#### Scenario: Recommended API follows the listed families
- **WHEN** the API access page lists "use chat completions for Kimi" and the caller can reach a Kimi model and `anthropic/claude-sonnet-4-5`
- **THEN** the Kimi model's recommended API is `chat_completions` with family key `kimi`, and the Claude model's is `responses` with family key `claude`

#### Scenario: Family list unreadable
- **WHEN** the chat completions family list cannot be read
- **THEN** every model's recommended API is `responses` and a warning is logged

### Requirement: Bare model ids
KeyConnect SHALL own an alias set generated from the catalog: a bare model id maps to its provider-prefixed id when exactly one provider family has it. An ambiguous bare id MUST get HTTP 404 listing the prefixed candidates.

#### Scenario: Unique bare id
- **WHEN** Claude Code requests model `claude-sonnet-4-5` and only Anthropic lists it
- **THEN** the request is routed as `anthropic/claude-sonnet-4-5`

#### Scenario: Ambiguous bare id
- **WHEN** a client requests `gpt-4.1` and both OpenAI and GitHub Copilot list it
- **THEN** the response is HTTP 404 naming `openai/gpt-4.1` and `github_copilot/gpt-4.1`

### Requirement: Outbound fetch guard
Every external provider and catalog fetch by keyconnect-api SHALL go only to hosts allowlisted in its source or provider definition, over HTTPS, to a validated public address (no private, link-local, loopback or ULA address) that the connection then uses, without following redirects, with a 30-second timeout and a size cap. Internal services (LiteLLM, Keycloak, Redis) and the operator webhook SHALL use a separate allowlist.

#### Scenario: Host resolves to a private address
- **WHEN** an allowlisted provider host resolves to `10.0.0.5`
- **THEN** the fetch is refused and logged

#### Scenario: DNS rebinding
- **WHEN** a provider host resolves to a public address during validation and to `127.0.0.1` on a second lookup
- **THEN** the connection goes to the validated public address

#### Scenario: Redirect
- **WHEN** a catalog source answers with HTTP 302
- **THEN** the redirect is not followed and the fetch fails

### Requirement: Outbound fetch size caps
Size caps SHALL use MB = 10^6 bytes: 50,000,000 bytes for the catalog and Artificial Analysis, 5,000,000 bytes for provider model-list, OAuth and usage responses. Over the cap the fetch SHALL be aborted and counted as failed.

#### Scenario: Provider response over the cap
- **WHEN** a provider usage endpoint returns a 5,000,001-byte body
- **THEN** the fetch is aborted and counted as failed, while a 5,000,000-byte body is read

### Requirement: No secrets or content in logs
No log of any KeyConnect component or LiteLLM SHALL contain prompts, completions, OAuth tokens, API keys or the LiteLLM master key. A log-scrubbing test SHALL check this on every release.

#### Scenario: Log-scrubbing test
- **WHEN** the test runs requests with a marker prompt, a marker API key and a token refresh, then scans all container logs
- **THEN** none of the markers, tokens or the master key appear

### Requirement: LiteLLM update pipeline
KeyConnect SHALL ship LiteLLM `main-stable` pinned by digest, the same version in the image and in the Python workspace. The pin is moved by hand while a release is prepared, to the newest `main-stable`. No bot opens updates and a running server MUST NOT change its LiteLLM version by itself. Before the release tag a maintainer MUST run the release dry run on the branch (recorded-fixture suite and every stack test); a failure blocks the release. Operators get the new LiteLLM by updating `KEYCONNECT_VERSION`.

#### Scenario: New LiteLLM release passes
- **WHEN** a maintainer pins the newest `main-stable` while preparing a release and the dry run passes
- **THEN** the release ships that LiteLLM version

#### Scenario: New LiteLLM release breaks conformance
- **WHEN** a suite fails on the new digest
- **THEN** the release is not tagged with it until the failure is fixed or the previous digest is restored

#### Scenario: Image and workspace differ
- **WHEN** only one of the image digest and the Python pin is moved
- **THEN** the test suite fails and names both versions

### Requirement: Rollback one minor version
Rollback SHALL be supported one minor version back, unless the release declares a newer minimum rollback version (release-deployment "Declared minimum rollback version"), in which case the backup is restored. KeyConnect migrations SHALL otherwise be expand/contract so version N-1 runs on schema N. A Postgres backup SHALL be taken nightly and before every upgrade. CI SHALL check LiteLLM Prisma migrations and the Keycloak and Postgres major versions between releases, and block automatic rollback across a destructive migration or a Keycloak or Postgres major, in which case the backup is restored.

#### Scenario: Rollback on the same schema
- **WHEN** an operator rolls back from 1.4 to 1.3 after KeyConnect migrations of 1.4 ran
- **THEN** 1.3 starts and serves requests on the 1.4 schema

#### Scenario: Destructive LiteLLM migration
- **WHEN** the LiteLLM digest in 1.4 includes a migration that drops a column
- **THEN** CI marks automatic rollback to 1.3 as blocked and the release notes say rollback requires restoring the pre-upgrade backup

#### Scenario: Keycloak major changed
- **WHEN** release 1.4 moves Keycloak from major 25 to major 26 and an operator rolls back to 1.3
- **THEN** automatic rollback is blocked and the pre-upgrade backup is restored

### Requirement: Rollback beyond one minor refused
A startup guard SHALL exit non-zero with "rollback beyond one minor; restore the backup" when the KeyConnect schema is more than one minor version newer than the starting release.

#### Scenario: Rollback two minor versions
- **WHEN** an operator starts 1.2 on a 1.4 schema
- **THEN** the startup guard exits non-zero with "rollback beyond one minor; restore the backup"

### Requirement: Anthropic usage headers reach the client
A response served by an Anthropic account SHALL carry that account's `anthropic-ratelimit-unified-*` response headers
unchanged, streamed or not, in every dialect.

#### Scenario: pi shows the 5-hour window
- **WHEN** pi sends a request through KeyConnect that a Claude Max account serves and Anthropic answers with `anthropic-ratelimit-unified-5h-utilization: 0.42`
- **THEN** the response to pi carries `anthropic-ratelimit-unified-5h-utilization: 0.42`

#### Scenario: Other providers
- **WHEN** an OpenAI account serves the request
- **THEN** no `anthropic-ratelimit-unified-*` header is added

### Requirement: Prompt caching on Anthropic requests
A request KeyConnect routes to Anthropic's own API (`api.anthropic.com`), in any dialect, with no `cache_control` of
its own SHALL get Anthropic's top-level automatic breakpoint `cache_control: {"type": "ephemeral"}`; one with its own
breakpoints SHALL be sent unchanged. `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off` SHALL turn it off. A conversation on one
account SHALL use at most 1.5 times the input quota it uses sent directly with pi's Anthropic provider.

#### Scenario: pi over the Responses API
- **WHEN** pi sends a 4-turn conversation with 16,000 tokens of system prompt through KeyConnect to a Claude Max account over the Responses API
- **THEN** each upstream `/v1/messages` body carries top-level `cache_control: {"type": "ephemeral"}`
- **AND** turns 2 to 4 report cache read tokens above 15,000 and uncached input below 500

#### Scenario: Client sets its own breakpoints
- **WHEN** a Messages request with `cache_control` on its system block and last message is routed to a Claude account
- **THEN** the upstream body has those breakpoints and no top-level `cache_control`

#### Scenario: Streamed request
- **WHEN** pi streams a Responses, Chat Completions or Messages request to a Claude account
- **THEN** the upstream body carries the top-level breakpoint

#### Scenario: Not Anthropic's own API
- **WHEN** a request is routed to an OpenAI deployment, a Z.ai deployment (`anthropic/*` on `api.z.ai`), an Anthropic API-key account the user pointed at another host, Bedrock or Vertex
- **THEN** no `cache_control` is added

#### Scenario: Unset breakpoint fields
- **WHEN** a client sends `"cache_control": null` on a block, or a tool schema with a property named `cache_control`
- **THEN** the request counts as having no breakpoint and gets the top-level one

#### Scenario: Turned off by the operator
- **WHEN** LiteLLM runs with `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off`
- **THEN** no `cache_control` is added to any request

### Requirement: Only the server with the config file writes its values
A keyconnect-api without the config file (`KEYCONNECT_CONFIG_FILE`) SHALL NOT write any value the file holds
(`connect.allowedBaseHosts`, `compat.claudeCode`, the used `catalog.acceptNext`, `modelInsight.map`): another replica may
have the file. Where the file exists, a removed key SHALL take effect as its default.

#### Scenario: Second server without the config folder
- **WHEN** one keyconnect-api allows `fake-provider` as a base host and a second one starts without the file
- **THEN** requests to that provider keep working

#### Scenario: Setting removed
- **WHEN** `connect.allowedBaseHosts` is removed from the file and that server restarts
- **THEN** requests to that host are refused

### Requirement: Admin timeouts applied per request
The gateway's pre-call hook SHALL drop a client-sent `timeout`, `stream_timeout` or `request_timeout` and set the
request's timeouts from the model's connection settings in redis-kc `kc:cfg:model_settings` (re-read at most every
`COMPAT_TTL_S`; a dated snapshot takes its alias's). Without model settings the route's deployment values, then
`router_settings`, apply. The stream total cap stays. redis-kc down or a bad value SHALL keep the last settings.

#### Scenario: Model setting wins over the route
- **WHEN** `openai/o3-pro` has a first-byte timeout of 300 s and its OpenAI API route 120 s
- **THEN** a streamed `o3-pro` request is sent with `stream_timeout` 300

#### Scenario: Client timeout dropped
- **WHEN** a client sends `"timeout": 5000` in a request body for a model without settings
- **THEN** the request reaches LiteLLM without the client's timeout and the gateway's 600 s applies

#### Scenario: Dated version inherits
- **WHEN** `anthropic/claude-haiku-4-5` has a whole-answer timeout of 120 s and a client calls
  `anthropic/claude-haiku-4-5-20251001`
- **THEN** that request is sent with `timeout` 120

### Requirement: Prompt caching on every provider
A conversation routed through KeyConnect to any catalog provider that caches prompts SHALL read the provider's cache
from its second turn and SHALL use at most 1.5 times the weighted input it uses sent directly. KeyConnect SHALL keep
cache fields (`cache_control`, `prompt_cache_key`) and the prompt prefix the same on every turn, and SHALL add
Anthropic's breakpoint wherever the upstream needs `cache_control` for an Anthropic model and the request has none.

#### Scenario: Automatic cache provider
- **WHEN** pi sends a 4-turn conversation with 16,000 tokens of system prompt through KeyConnect to an OpenAI API, ChatGPT, Kimi, DeepSeek or Gemini account
- **THEN** turns 2 to 4 report cached input above 10,000 tokens

#### Scenario: Anthropic model on OpenRouter
- **WHEN** a request without `cache_control` is routed to `openrouter/anthropic/claude-sonnet-4.5`
- **THEN** the upstream body carries Anthropic's breakpoint and turn 2 reads the cache

#### Scenario: Anthropic model on Copilot
- **WHEN** a chat completions request without breakpoints is routed to a Copilot `claude-` model
- **THEN** the first system message and the last message carry `copilot_cache_control` `{"type": "ephemeral"}`

#### Scenario: Cache key kept
- **WHEN** pi sends `prompt_cache_key` "s-1" to a ChatGPT account
- **THEN** the upstream header `session_id` and the body's `prompt_cache_key` are both the conversation's `litellm_session_id`, the same on every turn

#### Scenario: Gemini session
- **WHEN** two turns of one conversation go to a Google AI Pro account
- **THEN** both Code Assist requests carry the same `request.session_id`, and another conversation carries another

#### Scenario: Off switch
- **WHEN** the operator sets `KEYCONNECT_PROMPT_CACHE=off` (or the older `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off`)
- **THEN** KeyConnect adds no breakpoint and sends no `prompt_cache_key` in ChatGPT's body; the conversation id is still passed

#### Scenario: Stable prefix
- **WHEN** the same conversation is sent twice through Claude Code compat
- **THEN** the upstream bodies are identical up to the last message

#### Scenario: Provider without caching
- **WHEN** a request goes to a Mistral account
- **THEN** nothing is added and the KPI cache share is 0

### Requirement: One cache figure for every provider
KeyConnect SHALL record each provider's cached input tokens as `cache_read_tokens` in the request event.

#### Scenario: DeepSeek usage
- **WHEN** DeepSeek answers with `prompt_cache_hit_tokens` 12000
- **THEN** the request event records `cache_read_tokens` 12000

#### Scenario: Kimi usage
- **WHEN** Kimi answers with a top-level `usage.cached_tokens` 12000
- **THEN** the request event records `cache_read_tokens` 12000

### Requirement: LiteLLM gets the conversation id
KeyConnect SHALL set LiteLLM's `litellm_session_id` on every model request, in every dialect and for every provider, to a UUID derived from the caller's API key and the conversation key. It SHALL replace an id LiteLLM found or generated. Passing it on SHALL be left to the provider's handler: KeyConnect MUST NOT keep a list of providers or provider headers for it, apart from restoring the `prompt_cache_key` LiteLLM drops for ChatGPT, and MUST NOT turn on LiteLLM's session affinity.

#### Scenario: pi on a provider that requires a session
- **WHEN** pi sends two turns of a conversation to an OpenCode Go model
- **THEN** both upstream requests carry the same `x-opencode-session` and are answered

#### Scenario: Client without any id
- **WHEN** a plain OpenAI or Anthropic client sends two turns of one conversation without any id, and then a conversation with another first message
- **THEN** the two turns carry the same `x-opencode-session` and the other conversation another one

#### Scenario: Two people with the same id
- **WHEN** Ana and Ben send `prompt_cache_key` "my-app", and no session header, to the same shared OpenCode Go account
- **THEN** the upstream session ids differ

#### Scenario: Nothing of the client's id goes out
- **WHEN** a client sends `prompt_cache_key` "anna.schmidt@example.com", one with a line break, or one of 300 characters to an OpenCode Go model
- **THEN** `x-opencode-session` is a UUID, the same on every turn, and the request is answered

#### Scenario: Provider that wants no id
- **WHEN** the same request goes to a Groq account with and without a conversation id
- **THEN** URL, headers and body are identical

### Requirement: A client's own session fields stay
A session header or top-level `session_id` the client sent itself SHALL be left as sent, and the conversation SHALL be pinned by the same value.

#### Scenario: Client addresses the provider itself
- **WHEN** opencode sends `x-session-affinity` "0199-abc" to a Fireworks account
- **THEN** Fireworks receives "0199-abc" and the conversation is pinned by the same value

### Requirement: Every offered provider is swept before a release
A release SHALL be stopped unless one request per offered provider, dialect and streaming mode, sent through the built LiteLLM image without network, gives the same upstream request with and without the conversation id, apart from the session header or body field named per provider in the test's expectation file. A provider, dialect and streaming mode that sends no request SHALL be named in that file with its reason. An offered provider that sends no request in any of them SHALL stop the release, unless the reason is the missing network of the check itself.

#### Scenario: LiteLLM update drops a header
- **WHEN** a new LiteLLM image no longer sends `x-session-affinity` to Fireworks
- **THEN** the sweep fails and names the provider, dialect and header

#### Scenario: New provider
- **WHEN** a new LiteLLM image adds a provider that sends the id in a header or body field not in the expectation file
- **THEN** the sweep fails until the file is updated in the same pull request

### Requirement: A request body cannot set provider headers
A request whose body has `extra_headers`, `organization`, `provider_affinity_header` or `provider_specific_header` SHALL be refused with 400 naming the field. The client's own HTTP headers are forwarded as before.

#### Scenario: Another organization on a shared account
- **WHEN** a member sends `extra_headers` with `openai-organization` in the body
- **THEN** the answer is 400 "extra_headers is not allowed in a request body. Send the header with the request." and nothing is sent to the provider

#### Scenario: Claude Code's own headers
- **WHEN** Claude Code sends `anthropic-beta` as an HTTP header
- **THEN** it reaches Anthropic

### Requirement: Fields every pi request has never fail a provider
For a provider outside KeyConnect's capability table, a thinking level LiteLLM's parameter list for the model lacks SHALL be passed to the provider, and a `prompt_cache_key` SHALL be left out when LiteLLM takes it for the model in neither its Chat Completions nor, for a Responses request, its Responses parameters.

#### Scenario: Thinking on OpenCode Go
- **WHEN** pi asks `opencode_go/glm-5.3` with thinking "low", "high" or "off"
- **THEN** OpenCode receives `reasoning_effort` "low", "high" or "none" and answers

#### Scenario: Cache key on a model served in Claude's format
- **WHEN** pi sends `prompt_cache_key` to `opencode_go/claude-haiku-5-5`
- **THEN** the request is sent without that field

### Requirement: Every thinking block of an earlier answer goes back
A replayed answer SHALL reach the provider with every thinking block it was written with, in the same order and place, also when several blocks stand directly next to each other. It SHALL hold for plain text answers and for answers with the client's own tool calls. In a request with the provider's server-side tools, adjacent blocks MAY follow LiteLLM's rule, because the provider refuses blocks whose hidden step is missing.

#### Scenario: Thinking followed by narration
- **WHEN** Claude answers with a thinking block, a narration block and a text, and the client replays the answer over Responses in the next turn
- **THEN** both blocks with their signatures stand before the text in the provider request

#### Scenario: Text between two thinking blocks
- **WHEN** an answer is thinking, text, thinking, text and is replayed over Responses
- **THEN** the provider receives the four blocks in that order

### Requirement: Follow-up without its earlier turns refused
A Responses request that names a `previous_response_id` whose earlier turns can't be found, sent to a provider without a Responses API and with input that does not carry the conversation itself, SHALL be refused with a clear error. It MUST NOT be answered as if it were a new conversation.

#### Scenario: Provider without a Responses API
- **WHEN** a client sends only a new message and the `previous_response_id` of an answer by a chat-only provider, and prompts are not stored
- **THEN** it receives a 400 that names the previous response, and no provider is called
