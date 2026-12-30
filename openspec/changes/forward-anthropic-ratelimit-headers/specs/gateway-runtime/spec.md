## ADDED Requirements

### Requirement: Anthropic usage headers reach the client
A response served by an Anthropic account SHALL carry that account's `anthropic-ratelimit-unified-*` response headers
unchanged, streamed or not, in every dialect.

#### Scenario: pi shows the 5-hour window
- **WHEN** pi sends a request through KeyConnect that a Claude Max account serves and Anthropic answers with `anthropic-ratelimit-unified-5h-utilization: 0.42`
- **THEN** the response to pi carries `anthropic-ratelimit-unified-5h-utilization: 0.42`

#### Scenario: Other providers
- **WHEN** an OpenAI account serves the request
- **THEN** no `anthropic-ratelimit-unified-*` header is added
