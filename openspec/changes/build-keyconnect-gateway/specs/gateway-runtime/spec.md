# gateway-runtime Specification

## Purpose
Defines how KeyConnect runs on unmodified, auto-updated LiteLLM: the extension-point boundary between LiteLLM, the thin keyconnect-plugin and the keyconnect-api service, the live model catalog, and the LiteLLM update pipeline.

## ADDED Requirements

### Requirement: Unmodified LiteLLM image
The gateway image SHALL be built `FROM` the official LiteLLM image pinned by digest, adding only the keyconnect-plugin package and configuration. It MUST NOT contain a fork, a source patch or the `litellm-enterprise` package.

#### Scenario: Gateway image contents
- **WHEN** the gateway image is built for a release
- **THEN** its base layer is the official LiteLLM image referenced by an immutable digest
- **AND** the only additions are the keyconnect-plugin package and configuration files
- **AND** the installed LiteLLM package files are identical to those in the official image

### Requirement: Public extension points only
The plugin SHALL reach LiteLLM only through public extension points: callbacks loaded from `litellm_settings.callbacks` (pre-call, success logging and post-call failure hooks) and a custom routing strategy the plugin installs at startup. All other KeyConnect logic SHALL live in keyconnect-api.

#### Scenario: Hooks are active after startup
- **WHEN** the gateway starts with the KeyConnect configuration
- **THEN** the KeyConnect pre-call, success logging and failure hooks run on every proxied request
- **AND** the KeyConnect routing strategy is the one the router uses to choose among accounts

### Requirement: Sticky routing through LiteLLM affinity
Sticky routing SHALL use LiteLLM's built-in deployment affinity (session id, user key and Responses `previous_response_id`); KeyConnect adds only the account-choice strategy. Pins MUST be scoped to the caller's key so one client cannot steer another's pins. Which account a conversation starts on is defined by `share-requests`.

#### Scenario: Follow-up turn stays on its account
- **WHEN** a client sends a Responses request with the `previous_response_id` of a turn served by account A
- **THEN** the request is routed to account A while A has room

#### Scenario: Pins cannot be steered across keys
- **WHEN** a client with a different API key sends the same session id as another user's conversation
- **THEN** its routing is not decided by the other user's pin

### Requirement: Virtual keys instead of custom auth
API keys SHALL be authenticated by LiteLLM's own virtual keys, so LiteLLM spend logs, budgets and the LiteLLM admin site keep working. The gateway MUST NOT replace LiteLLM authentication with a custom auth hook. Key creation and mapping to people are defined by `identity`.

#### Scenario: Request with a KeyConnect API key
- **WHEN** a client calls `/v1/responses` with a valid KeyConnect API key
- **THEN** LiteLLM authenticates it as a virtual key
- **AND** the request appears in LiteLLM's spend logs under that key

### Requirement: LiteLLM state changed only through its management API
keyconnect-api SHALL create, update and delete LiteLLM deployments, keys and teams only through LiteLLM's management endpoints (for example `/model/new`, `/model/update`, `/model/delete`), stored in LiteLLM's database, without restarting LiteLLM. Account metadata and reconciliation are defined by `litellm-admin`.

#### Scenario: New account becomes routable without restart
- **WHEN** keyconnect-api adds an account through `/model/new`
- **THEN** requests can route to the new account without a LiteLLM restart

### Requirement: Subscription tokens supplied by keyconnect-api
Subscription credentials SHALL reach LiteLLM only as deployment keys written by keyconnect-api. Claude Pro/Max accounts MUST use LiteLLM's built-in Anthropic provider with the OAuth token, with no custom provider. LiteLLM file-based token stores that refresh on their own (such as the ChatGPT local auth file) MUST NOT be used.

#### Scenario: Claude subscription routed natively
- **WHEN** a Claude Pro/Max account is connected
- **THEN** it is an `anthropic/*` deployment whose key is the account's `sk-ant-oat` token kept fresh by keyconnect-api

#### Scenario: No competing token refresh
- **WHEN** a ChatGPT subscription account is used
- **THEN** LiteLLM reads its token from the deployment written by keyconnect-api, not from a local auth file
- **AND** no LiteLLM component refreshes that token on its own

### Requirement: Custom provider only where LiteLLM lacks one
A custom LiteLLM provider SHALL be added only for a subscription provider LiteLLM cannot call natively, and it MUST be installed through LiteLLM's public custom provider extension point.

#### Scenario: Provider supported by LiteLLM
- **WHEN** a subscription provider is already supported by a LiteLLM provider
- **THEN** its accounts use that LiteLLM provider and no custom provider is registered for it

### Requirement: Model map served by keyconnect-api
LiteLLM's model map URL SHALL point at keyconnect-api, which serves the map bundled in the pinned LiteLLM image overlaid with the catalog. LiteLLM MUST NOT pull model data from GitHub at runtime. After each catalog change keyconnect-api SHALL trigger `/reload/model_cost_map` so every worker uses the new map.

#### Scenario: Reload reaches every worker
- **WHEN** the catalog adds a model and keyconnect-api triggers the model map reload
- **THEN** every LiteLLM worker reports the new model's context window and price

#### Scenario: No GitHub model data
- **WHEN** the gateway starts or reloads its model map
- **THEN** no request is made to GitHub for model data

### Requirement: Hourly catalog from models.dev with validation
keyconnect-api SHALL fetch `https://models.dev/api.json` hourly and validate it (valid JSON, expected schema, no mass disappearance of models). On failure it MUST keep the last good copy. OpenRouter's model list SHALL be used only to fill gaps, never to override models.dev prices.

#### Scenario: Invalid catalog download
- **WHEN** the hourly models.dev download is not valid JSON or does not match the expected schema
- **THEN** the served model map stays at the last good copy
- **AND** the failure is logged

#### Scenario: Mass disappearance
- **WHEN** a new models.dev download is missing a large share of previously known models
- **THEN** the download is rejected and the last good copy is kept

#### Scenario: Gap filled from OpenRouter
- **WHEN** a model is routable but absent from models.dev and present in OpenRouter's list
- **THEN** its metadata is taken from OpenRouter

### Requirement: Catalog merge rule
The served map SHALL convert models.dev data to LiteLLM's schema (per-million prices to per-token, limits, capability flags, provider ids), add new models and update fields models.dev knows. It MUST NOT delete LiteLLM-only details such as long-context price tiers or the 1h cache price.

#### Scenario: Price conversion
- **WHEN** models.dev lists an input price of 3 USD per million tokens
- **THEN** the served map lists an input cost of 0.000003 USD per token

#### Scenario: LiteLLM-only details kept
- **WHEN** the bundled map has a long-context price tier that models.dev does not describe
- **THEN** the served map still contains that tier

### Requirement: New models usable within the hour
Each account SHALL be a wildcard deployment per provider (for example `anthropic/*`), so a new model id routes without a LiteLLM release. A routable model missing from every source SHALL still work, with context and price shown as unknown and USD caps using the provider sibling price marked as an estimate.

#### Scenario: Newly released model
- **WHEN** a provider releases a model and models.dev lists it
- **THEN** within one hour the model routes through KeyConnect and its usage is costed

#### Scenario: Unknown model
- **WHEN** a user calls a model id the account can use but no catalog source lists
- **THEN** the request succeeds
- **AND** its context window and price are reported as unknown and any USD cap uses a sibling price marked as estimate

### Requirement: Per-account model availability
keyconnect-api SHALL ask each provider's model list with the account's own token hourly, jittered, using ETags where the provider supports them, to know which models each account may use.

#### Scenario: Account loses access to a model
- **WHEN** an account's provider model list no longer includes a model
- **THEN** after the next hourly check that account is no longer used for that model

### Requirement: Per-user model list
`GET /v1/models` SHALL list every model the caller can use through the accounts available to them, with context window, max output, prices, reasoning support and input types. The values MUST equal the metadata registered in LiteLLM.

#### Scenario: Model list follows the caller's accounts
- **WHEN** a user calls `GET /v1/models` with their API key
- **THEN** the response lists only models reachable through accounts their group can use
- **AND** each entry includes context window, max output, prices, reasoning support and input types

### Requirement: LiteLLM update pipeline
A daily Renovate scan SHALL open a pull request that bumps the pinned LiteLLM digest. CI MUST run the conformance suite defined by `protocol-conformance` on it, and a failing suite blocks the merge. A person merges the pull request; rollback is a revert of it. LiteLLM updates reach a server only as CI-tested release images.

#### Scenario: New LiteLLM release passes
- **WHEN** LiteLLM publishes a new image and the conformance suite passes on it
- **THEN** a pull request with the new digest is ready for a person to merge

#### Scenario: New LiteLLM release breaks conformance
- **WHEN** the conformance suite fails on the bumped digest
- **THEN** the pull request cannot be merged and the running version is unchanged

#### Scenario: Rollback
- **WHEN** a merged LiteLLM bump causes a problem in production
- **THEN** reverting the pull request restores the previous digest in the next release
