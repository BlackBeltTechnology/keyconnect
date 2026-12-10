# Spec Delta

## MODIFIED Requirements

### Requirement: Per-user model list served by keyconnect-api
keyconnect-api SHALL validate the API key through LiteLLM `/key/info`, cached 15 seconds and busted on revoke and group move through Redis pub/sub to every keyconnect-api replica, and list provider-prefixed ids the caller's group can reach with context window, max output, prices (input, output, and cache read and cache write where the catalog has them, else null), reasoning support and input types from the served catalog, the model's conformance family key when known, and the recommended API. The recommended API SHALL be `chat_completions` for a model whose served-id prefix belongs to a conformance family listed for chat completions (see protocol-conformance; account types sharing a prefix are treated together) and `responses` otherwise. It SHALL answer in Anthropic list shape when the request carries `anthropic-version`, else in OpenAI shape.

#### Scenario: Model list follows the caller's accounts
- **WHEN** a user calls `GET /v1/models` with their API key
- **THEN** the response lists only models reachable through accounts their group can use, such as `anthropic/claude-sonnet-4-5`
- **AND** each entry includes context window, max output, prices (cache read and cache write null when the catalog has none), reasoning support, input types and the recommended API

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
