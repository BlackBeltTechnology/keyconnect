# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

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
