## MODIFIED Requirements

### Requirement: Claude Code compat skips Claude Code
Claude Code compat MUST leave a request unchanged when it already comes from Claude Code (client user agent `claude-cli/*`, or the identity block already first), and a compat failure MUST NOT block the request. The identity block MUST NOT carry a cache breakpoint of its own.

#### Scenario: Claude Code itself
- **WHEN** Claude Code (user agent `claude-cli/2.1.327`) sends a recorded Messages request routed to a Claude Max account
- **THEN** the upstream body is the recorded body, with no second identity block and no duplicated beta

## ADDED Requirements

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
