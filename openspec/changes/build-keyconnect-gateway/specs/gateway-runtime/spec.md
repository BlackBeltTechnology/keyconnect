# gateway-runtime Specification

## Purpose
Defines how KeyConnect runs on unmodified, auto-updated LiteLLM: the extension-point boundary between LiteLLM, the thin keyconnect-plugin and the keyconnect-api service, the single routing locus and its shared state, affinity, failover and cooldown, the live model catalog, and the LiteLLM update pipeline.

## ADDED Requirements

### Requirement: Unmodified LiteLLM image
The gateway image SHALL be built `FROM` the official LiteLLM image pinned by digest, adding only the keyconnect-plugin package and configuration. It MUST NOT contain a fork or a source patch. KeyConnect MUST add nothing that imports or enables `litellm-enterprise` and MUST use no licensed LiteLLM feature; the base image may still ship that package.

#### Scenario: Gateway image contents
- **WHEN** the gateway image is built for a release
- **THEN** its base layer is the official LiteLLM image referenced by an immutable digest
- **AND** the only additions are the keyconnect-plugin package and configuration files
- **AND** the installed LiteLLM package files are identical to those in the official image

#### Scenario: No enterprise feature enabled
- **WHEN** the plugin and configuration are scanned in CI
- **THEN** no module imports `litellm_enterprise` and no configuration key enables a licensed feature

### Requirement: Public extension points with one documented exception
The plugin SHALL reach LiteLLM through public extension points: callbacks loaded from `litellm_settings.callbacks` (pre-call, success logging, post-call failure and streaming iterator hooks). The one documented exception is installing the routing strategy with `router.set_custom_routing_strategy`, an internal touchpoint pinned to the LiteLLM digest and covered by a conformance test (see `protocol-conformance`). All other KeyConnect logic SHALL live in keyconnect-api.

#### Scenario: Hooks are active after startup
- **WHEN** the gateway starts with the KeyConnect configuration
- **THEN** the KeyConnect pre-call, success logging, failure and streaming iterator hooks run on every proxied request
- **AND** the router's routing strategy is the KeyConnect strategy

### Requirement: One routing locus
The KeyConnect routing strategy SHALL be the only place that selects a deployment. It applies group isolation, the per-account model allow-list, sharing on/off, the owner's limit, gifts, the caller's queue and the fair split (policies defined by `quota` and `share-requests`). The pre-call hook MUST only validate input and reject; it MUST NOT choose accounts.

#### Scenario: Pre-call hook does not route
- **WHEN** a valid request passes the pre-call hook
- **THEN** the hook leaves the target deployment unset and the routing strategy picks it

#### Scenario: Group isolation in the strategy
- **WHEN** a caller in group "platform" requests a model served only by an account in group "research"
- **THEN** the strategy selects no deployment of group "research"

### Requirement: Fail closed without the routing strategy
The gateway SHALL check that the KeyConnect routing strategy is installed at startup and after every router rebuild. When it is not installed, model requests MUST be rejected with HTTP 503 and a KeyConnect error body instead of falling back to LiteLLM's default routing.

#### Scenario: Strategy missing after a router rebuild
- **WHEN** a router rebuild leaves LiteLLM's default routing strategy active
- **THEN** the next model request receives HTTP 503 with error type `keyconnect_routing_unavailable`
- **AND** no deployment is called

### Requirement: Shared live ledger in Redis
KeyConnect's live ledger (window usage, in-flight reservations, gifts, queue, pins and cooldowns) SHALL live in Redis under the `kc:` key namespace and be changed only with atomic operations. Postgres (KeyConnect database) SHALL be the system of record. A snapshot SHALL be written to `kc_*` model_info at most every 5 minutes for display only and MUST NOT be read for enforcement.

#### Scenario: Two replicas see one ledger
- **WHEN** replica 1 reserves window usage for a request on account A
- **THEN** replica 2 sees that reservation in Redis before its next routing decision for account A

#### Scenario: Snapshot is not enforced
- **WHEN** a `kc_windows` value in model_info is older than the Redis ledger
- **THEN** routing decisions use the Redis ledger value

### Requirement: Fail closed for shared sources
When Redis or keyconnect-api is unavailable, the routing strategy SHALL serve the caller only from the caller's own accounts using the last known state, MUST NOT route to shared accounts, gifts or other groups, and SHALL log the condition. It MUST never fail open across groups.

#### Scenario: Redis down
- **WHEN** Redis is unreachable and a caller with one own Claude account and a gift requests a Claude model
- **THEN** the request is served only by the caller's own account
- **AND** a log entry records that shared sources are disabled

### Requirement: Affinity through LiteLLM features
The gateway SHALL enable LiteLLM's `responses_api_deployment_check` and `session_affinity` and MUST NOT enable API-key deployment affinity. The conversation key SHALL be, in order: `previous_response_id`, then a session id (`x-session-id` header, Responses `prompt_cache_key`, Anthropic `metadata.user_id`), else none and the request is routed fresh. Which account a conversation starts on is defined by `share-requests`.

#### Scenario: Follow-up turn stays on its account
- **WHEN** a client sends a Responses request with the `previous_response_id` of a turn served by account A and A is still allowed for the caller
- **THEN** the request is routed to account A

#### Scenario: No conversation key
- **WHEN** a request carries no `previous_response_id`, no session header, no `prompt_cache_key` and no `metadata.user_id`
- **THEN** the strategy routes it fresh without any pin

### Requirement: Pins are scoped and re-validated
A pin SHALL last 1 hour and be scoped to the caller's API key. The routing strategy SHALL re-validate every pinned deployment and drop the pin when its account's gate closes for the caller, its gift ends, the account cools down, or the caller changes group.

#### Scenario: Pins cannot be steered across keys
- **WHEN** a client with a different API key sends the same session id as another user's conversation
- **THEN** its routing is not decided by the other user's pin

#### Scenario: Pin dropped when the gift ends
- **WHEN** a conversation is pinned to a gifted account and the gift ends
- **THEN** the next turn is routed fresh by the strategy and the pin is removed

#### Scenario: Pin expires
- **WHEN** a pinned conversation sends its next turn 61 minutes after the previous one
- **THEN** the request is routed fresh

### Requirement: Failover keeps signatures valid
A conversation SHALL move only to another account of the same provider family serving the same model. A retry on another account SHALL happen only before the first byte is sent to the client; after that the client MUST receive the error (as a stream error event when streaming). Thinking signatures MUST NOT be stripped to make a move succeed.

#### Scenario: Failure before the first byte
- **WHEN** Claude account A returns HTTP 500 before any byte is streamed and Claude account B in the caller's queue serves the same model
- **THEN** the request is retried on account B

#### Scenario: Failure after the first byte
- **WHEN** account A fails after 3 stream events were sent to the client
- **THEN** the client receives a stream error event and no retry is made

#### Scenario: No cross-family move
- **WHEN** the only other source with room serves the model through a different provider family
- **THEN** the conversation is not moved there

### Requirement: Model-conditional queue errors
The strategy SHALL use the first queue item that can serve the requested model and has room. If no account in the caller's group serves the model, it SHALL return HTTP 404 `model_not_available_in_group`. If accounts exist but none has room, it SHALL return HTTP 429 with type `keyconnect_no_room` and `Retry-After` set to the earliest reset, in the error format of the request's dialect.

#### Scenario: Model not served in the group
- **WHEN** a caller requests `gemini/gemini-2.5-pro` and no account in the caller's group serves it
- **THEN** the response is HTTP 404 with error code `model_not_available_in_group`

#### Scenario: No room
- **WHEN** every account serving the model is closed for the caller and the earliest reset is in 1200 seconds
- **THEN** the response is HTTP 429 with type `keyconnect_no_room` and `Retry-After: 1200`
- **AND** the body is a valid error for Responses, Chat Completions or Messages, matching the request's endpoint

### Requirement: KeyConnect 429s do not cool down accounts
A 429 originated by KeyConnect MUST NOT trigger a provider cooldown on any deployment and SHALL be counted as a separate KPI class (see `usage-kpis`).

#### Scenario: No-room rejection
- **WHEN** KeyConnect returns `keyconnect_no_room` to a caller
- **THEN** no account enters cooldown and the request is counted in the KeyConnect 429 class

### Requirement: Cooldown rules
After a provider 429 with a reset (header or usage endpoint) the account SHALL cool down until that reset, clamped to 31 days with longer values logged as anomalies. A 429 without a reset SHALL cool down 60 seconds, doubling up to 15 minutes. A 5xx or timeout SHALL back off 30 seconds, doubling up to 5 minutes. Cooldowns live in the Redis ledger.

#### Scenario: 429 with a reset
- **WHEN** a Claude account returns 429 with a reset 50 minutes away
- **THEN** the account is not routed to for 50 minutes and the request is retried on the next source with room

#### Scenario: Repeated 429 without a reset
- **WHEN** an account returns 429 without a reset three times in a row
- **THEN** its cooldowns are 60, 120 and 240 seconds

#### Scenario: Repeated timeouts
- **WHEN** an account times out four times in a row
- **THEN** its backoffs are 30, 60, 120 and 240 seconds, never above 300 seconds

### Requirement: Auth failures refresh once
On a provider 401 or 403 the gateway SHALL ask keyconnect-api to refresh the account's token once and retry before the first byte. Only a refresh rejected with an `invalid_grant`-class error SHALL mark the account "needs login" (see `subscription-accounts`).

#### Scenario: Expired token
- **WHEN** a provider returns 401 and the refresh succeeds
- **THEN** the request is retried once with the new token before any byte is sent to the client

#### Scenario: Refresh rejected
- **WHEN** the refresh after a 401 fails with `invalid_grant`
- **THEN** the account is marked "needs login" and the request moves on as a failure before the first byte

### Requirement: Virtual keys instead of custom auth
API keys SHALL be authenticated by LiteLLM's own virtual keys, so LiteLLM spend logs and the LiteLLM admin site keep working. The gateway MUST NOT replace LiteLLM authentication with a custom auth hook. Key creation and mapping to people are defined by `identity`.

#### Scenario: Request with a KeyConnect API key
- **WHEN** a client calls `/v1/responses` with a valid KeyConnect API key
- **THEN** LiteLLM authenticates it as a virtual key
- **AND** the request appears in LiteLLM's spend logs under that key

### Requirement: Key format
API keys SHALL use LiteLLM's virtual key format. KeyConnect SHALL request the `sk-kc-` prefix when the pinned LiteLLM version accepts custom key values, and otherwise use LiteLLM's default `sk-` prefix.

#### Scenario: Custom key values accepted
- **WHEN** the pinned LiteLLM version accepts a custom key value and a user creates an API key
- **THEN** the key starts with `sk-kc-`

### Requirement: Revocation within 60 seconds on every replica
Revoking a key SHALL delete it in LiteLLM and invalidate LiteLLM's key cache, so the key stops working within 60 seconds on every LiteLLM replica.

#### Scenario: Revoked key across replicas
- **WHEN** a key is revoked while two LiteLLM replicas have it cached
- **THEN** within 60 seconds requests with that key are rejected with HTTP 401 on both replicas

### Requirement: Default virtual key limits
Every KeyConnect virtual key SHALL be created with an RPM limit of 120 and a maximum of 8 parallel requests, enforced by LiteLLM key limits.

#### Scenario: Ninth parallel request
- **WHEN** a key has 8 requests in flight and sends a 9th
- **THEN** LiteLLM rejects the 9th request with HTTP 429

### Requirement: LiteLLM state changed only through its management API
keyconnect-api SHALL create, update and delete LiteLLM deployments, keys and teams only through LiteLLM's management endpoints (for example `/model/new`, `/model/update`, `/model/delete`) over the internal compose network, without restarting LiteLLM. Account metadata and reconciliation are defined by `litellm-admin`.

#### Scenario: New account becomes routable without restart
- **WHEN** keyconnect-api adds an account through `/model/new`
- **THEN** requests can route to the new account without a LiteLLM restart

### Requirement: Token propagation to every replica
After a token refresh keyconnect-api SHALL write only the changed `api_key` through `/model/update` and wait until every LiteLLM replica reports the new credential version, or 30 seconds, before the old token counts as retired. Pins and cooldowns stay in the Redis ledger so a router rebuild does not lose them.

#### Scenario: Update reaches all replicas
- **WHEN** keyconnect-api updates a refreshed Claude token and there are two LiteLLM replicas
- **THEN** it reads the credential version from both replicas and marks the old token retired once both report the new version

#### Scenario: Pins survive the update
- **WHEN** `/model/update` rebuilds the router for an account with 3 pinned conversations
- **THEN** the 3 pins and any cooldown on the account still apply afterwards

### Requirement: 401 right after a refresh is retried
A provider 401 within 60 seconds of a token refresh SHALL be retried once with the new token before the first byte.

#### Scenario: Replica still holds the old token
- **WHEN** a replica calls the provider with the old token 20 seconds after a refresh and gets 401
- **THEN** the request is retried once with the new token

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

### Requirement: Claude requests carry no added client identity
For Claude subscription accounts the gateway SHALL only supply the OAuth token. KeyConnect MUST NOT add a client identity, system prompt, tool renaming or headers; LiteLLM's own OAuth beta header is allowed. A provider rejection SHALL be passed to the client unchanged (see `protocol-conformance`).

#### Scenario: Request shape on a Claude subscription
- **WHEN** a pi request is routed to a Claude Max account
- **THEN** the upstream request differs from pi's request only by the OAuth token and LiteLLM's OAuth beta header

### Requirement: Custom provider only where LiteLLM lacks one
A custom LiteLLM provider SHALL be added only for a subscription provider LiteLLM cannot call natively, and it MUST be installed through LiteLLM's public custom provider extension point.

#### Scenario: Provider supported by LiteLLM
- **WHEN** a subscription provider is already supported by a LiteLLM provider
- **THEN** its accounts use that LiteLLM provider and no custom provider is registered for it

### Requirement: Model map base extracted from the pinned image
A one-shot `model-map-init` job SHALL extract `model_prices_and_context_window_backup.json` from the pinned LiteLLM image into a volume keyed by the LiteLLM digest. keyconnect-api SHALL overlay the catalog on it and serve the result at `LITELLM_MODEL_COST_MAP_URL`.

#### Scenario: New LiteLLM digest
- **WHEN** the stack starts with a LiteLLM digest not seen before
- **THEN** `model-map-init` writes that digest's bundled map to a new volume path before keyconnect-api serves the map

### Requirement: LiteLLM starts only with the served map
LiteLLM SHALL depend on keyconnect-api being healthy and MUST refuse to start when the served model map is absent. LiteLLM MUST NOT pull model data from GitHub.

#### Scenario: Served map absent
- **WHEN** keyconnect-api returns no model map at `LITELLM_MODEL_COST_MAP_URL`
- **THEN** LiteLLM does not start and logs that the model map is missing

#### Scenario: No GitHub model data
- **WHEN** the gateway starts or reloads its model map
- **THEN** no request is made to GitHub for model data

### Requirement: Model map reload reaches every replica
LiteLLM SHALL run one worker per container. After each catalog change keyconnect-api SHALL call `/reload/model_cost_map` on every LiteLLM replica, discovered through compose DNS, and verify that each reports the new map version.

#### Scenario: Reload reaches every replica
- **WHEN** the catalog adds a model and there are two LiteLLM replicas
- **THEN** keyconnect-api reloads both and both report the new map version, context window and price

#### Scenario: Replica not updated
- **WHEN** one replica still reports the old map version after the reload
- **THEN** keyconnect-api retries the reload on that replica and logs the failure

### Requirement: Hourly catalog from models.dev
keyconnect-api SHALL fetch `https://models.dev/api.json` hourly. OpenRouter's model list SHALL be used only to fill gaps, never to override models.dev prices. On any validation failure keyconnect-api MUST keep the last good copy and log the failure.

#### Scenario: Gap filled from OpenRouter
- **WHEN** a model is routable but absent from models.dev and present in OpenRouter's list
- **THEN** its metadata is taken from OpenRouter

### Requirement: Catalog download validation
A catalog download SHALL be rejected when it exceeds 50 MB, takes longer than 30 seconds, redirects off-host, is not valid JSON or fails the expected schema. The whole copy SHALL be rejected when more than 10% of known models disappear or more than 25% of entries change price or context.

#### Scenario: Invalid catalog download
- **WHEN** the hourly models.dev download is not valid JSON
- **THEN** the served model map stays at the last good copy and the failure is logged

#### Scenario: Mass disappearance
- **WHEN** a download is missing 12% of previously known models
- **THEN** the download is rejected and the last good copy is kept

### Requirement: Catalog field bounds
Each catalog field SHALL be checked against bounds: price above 0 and below 1000 USD per million tokens, context window and max output at most 10,000,000 tokens. A field that fails keeps its last good value. A price or context change above 50% for an existing model SHALL be applied and logged as a catalog event.

#### Scenario: Out-of-range price
- **WHEN** a download lists an input price of 5000 USD per million tokens for a known model
- **THEN** that model keeps its last good input price and the rest of the download is applied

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

### Requirement: New models usable within the hour
Each account SHALL stay one wildcard deployment per provider (for example `anthropic/*`), so a new model id routes without a LiteLLM release. A routable model missing from every source SHALL still work, priced at the highest-priced sibling of the same provider family and marked as an estimate.

#### Scenario: Newly released model
- **WHEN** a provider releases a model and models.dev lists it
- **THEN** within one hour the model routes through KeyConnect and its usage is costed

#### Scenario: Unknown model
- **WHEN** a user calls a model id the account can use but no catalog source lists
- **THEN** the request succeeds
- **AND** its price is the highest-priced sibling in the same provider family, marked estimate, and its context window is reported as unknown

### Requirement: Per-account model allow-list
keyconnect-api SHALL ask each provider's model list with the account's own token hourly, jittered, using ETags where supported. The allowed model ids SHALL be stored in KeyConnect state and in the deployment's `kc_models` model_info, and the routing strategy SHALL route only allowed models to the account.

#### Scenario: Account loses access to a model
- **WHEN** an account's provider model list no longer includes a model
- **THEN** after the next hourly check that account is no longer used for that model

### Requirement: Per-user model list served by keyconnect-api
The proxy SHALL route exactly `GET /v1/models` and `GET /v1/models/{id}` to keyconnect-api; every other `/v1/*` path goes to LiteLLM. keyconnect-api SHALL validate the API key through LiteLLM `/key/info`, cached 60 seconds, and list provider-prefixed ids the caller's group can reach with context window, max output, prices, reasoning support and input types from the served catalog.

#### Scenario: Model list follows the caller's accounts
- **WHEN** a user calls `GET /v1/models` with their API key
- **THEN** the response lists only models reachable through accounts their group can use, such as `anthropic/claude-sonnet-4-5`
- **AND** each entry includes context window, max output, prices, reasoning support and input types

#### Scenario: Invalid key
- **WHEN** `GET /v1/models` is called with a revoked API key
- **THEN** the response is HTTP 401

### Requirement: Outbound fetch guard
Every outbound fetch by keyconnect-api SHALL go only to hosts allowlisted in its source or provider definition, over HTTPS, to a resolved public address (no private, link-local, loopback or ULA address), without following redirects, with a 30-second timeout and a size cap.

#### Scenario: Host resolves to a private address
- **WHEN** an allowlisted provider host resolves to `10.0.0.5`
- **THEN** the fetch is refused and logged

#### Scenario: Redirect
- **WHEN** a catalog source answers with HTTP 302
- **THEN** the redirect is not followed and the fetch fails

### Requirement: No secrets or content in logs
No log of any KeyConnect component or LiteLLM SHALL contain prompts, completions, OAuth tokens, API keys or the LiteLLM master key. A log-scrubbing test SHALL check this on every release.

#### Scenario: Log-scrubbing test
- **WHEN** the test runs requests with a marker prompt, a marker API key and a token refresh, then scans all container logs
- **THEN** none of the markers, tokens or the master key appear

### Requirement: LiteLLM update pipeline
Renovate SHALL track LiteLLM `main-stable` and open a pull request pinning the new digest. CI MUST run the recorded-fixture and live conformance suites defined by `protocol-conformance` on it; a failure blocks the merge. A merge leads to a release tag that builds images and installers. Operators bump `KEYCONNECT_VERSION` by Renovate or by hand.

#### Scenario: New LiteLLM release passes
- **WHEN** LiteLLM publishes a new `main-stable` image and both conformance suites pass on it
- **THEN** a pull request with the new digest is ready for a person to merge

#### Scenario: New LiteLLM release breaks conformance
- **WHEN** the conformance suite fails on the bumped digest
- **THEN** the pull request cannot be merged and the running version is unchanged

### Requirement: Rollback one minor version
Rollback SHALL be supported one minor version back. KeyConnect migrations SHALL be expand/contract so version N-1 runs on schema N. A Postgres backup SHALL be taken nightly and before every upgrade. CI SHALL check LiteLLM Prisma migrations between digests and block automatic rollback when one is destructive, in which case the backup is restored.

#### Scenario: Rollback on the same schema
- **WHEN** an operator rolls back from 1.4 to 1.3 after KeyConnect migrations of 1.4 ran
- **THEN** 1.3 starts and serves requests on the 1.4 schema

#### Scenario: Destructive LiteLLM migration
- **WHEN** the LiteLLM digest in 1.4 includes a migration that drops a column
- **THEN** CI marks automatic rollback to 1.3 as blocked and the release notes say rollback requires restoring the pre-upgrade backup
