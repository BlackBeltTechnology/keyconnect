# protocol-conformance Specification

## Purpose
Guarantees that KeyConnect passes messages through without rewriting, impersonation, silent drops or lost thinking signatures, and that a conformance suite driven by pi's own clients proves this before every release.

## ADDED Requirements

### Requirement: No prompt rewriting
The gateway SHALL forward request content as sent by the client. It MUST NOT add, remove, reorder or rewrite system messages, user messages, tool definitions or tool results, other than the dialect conversion LiteLLM performs for the target provider.

#### Scenario: Extra system messages kept
- **WHEN** a client sends a Responses request with two system messages and a tool result
- **THEN** the provider receives both system messages and the tool result in the original order
- **AND** no system message is added by KeyConnect

### Requirement: No client impersonation
The gateway MUST NOT imitate a specific client: it does not add another client's system prompt, identifying headers or user agent, and it does not run a client CLI (such as LiteLLM's Claude Code harness) to answer requests. Client-specific quirks belong in the client harness.

#### Scenario: Claude subscription request
- **WHEN** a pi request is routed to a Claude Pro/Max account
- **THEN** the provider request carries no Claude Code system prompt or Claude Code client headers added by KeyConnect
- **AND** no Claude Code CLI process is started

### Requirement: One endpoint, openai-responses for every model
Every model SHALL be usable through the `openai-responses` dialect at `https://<server>/v1` with the user's API key. This is the registration the API access page shows for pi, Codex and the OpenAI SDK.

#### Scenario: Same registration for every family
- **WHEN** pi is registered with `"api": "openai-responses"` and base URL `https://<server>/v1`
- **THEN** Claude, OpenAI, Gemini, DeepSeek and Kimi models all answer through that one provider entry

### Requirement: Claude thinking signatures survive
Over `openai-responses`, the gateway SHALL return Claude's signed thinking blocks inside the reasoning item's `encrypted_content` and, when the client replays those items with `store: false`, send them back to Claude unchanged and in their original order.

#### Scenario: Multi-turn thinking with tools on Claude
- **WHEN** pi sends a Claude request with `include: ["reasoning.encrypted_content"]`, receives thinking plus a tool call, and replays the reasoning item with the tool result
- **THEN** Claude accepts the next turn and continues the conversation
- **AND** the thinking signatures Claude receives are byte-identical to those it produced

### Requirement: Signatures are never fabricated
The gateway MUST NOT create, substitute or default a thinking signature. If a signature is missing or invalid, the provider's error SHALL be returned to the client unchanged instead of being hidden by a placeholder signature.

#### Scenario: Missing signature
- **WHEN** a client replays a Claude thinking block without its signature
- **THEN** the request is not sent with a placeholder signature
- **AND** the client receives the provider's error

### Requirement: Native Anthropic Messages for Claude-only tools
`/v1/messages` SHALL be available for tools that speak only the Anthropic API (such as Claude Code) and SHALL pass Claude requests through natively, including thinking blocks and signatures.

#### Scenario: Claude Code against KeyConnect
- **WHEN** Claude Code uses `ANTHROPIC_BASE_URL=https://<server>` with a KeyConnect API key and a Claude model
- **THEN** requests use `/v1/messages` and thinking blocks with signatures round-trip unchanged

### Requirement: Chat completions as a documented fallback
`/v1/chat/completions` SHALL work for every model for tools that support nothing else. The loss of Claude thinking between turns on this dialect is a documented downgrade, not a silent one.

#### Scenario: Chat-completions-only tool on Claude
- **WHEN** a tool uses `/v1/chat/completions` with a Claude model over several turns
- **THEN** every turn succeeds
- **AND** the documented downgrade lists that Claude's thinking is not carried between turns on this dialect

### Requirement: Reasoning carried for non-Claude families
Over `openai-responses`, reasoning returned by non-OpenAI reasoning models SHALL be returned to the client and carried into the next turn in the form those models expect (merged onto the answering message for DeepSeek and Kimi).

#### Scenario: DeepSeek multi-turn reasoning with tools
- **WHEN** pi runs a multi-turn thinking plus tool conversation with a DeepSeek reasoning model over `openai-responses`
- **THEN** each turn succeeds and the previous reasoning is sent on the answering message

### Requirement: No silent drops
Every item and content type of every supported dialect SHALL be handled exhaustively: converted, passed through, downgraded in a documented way, or rejected with an explicit HTTP 400 naming the unsupported type. No input or output item may disappear without one of these outcomes.

#### Scenario: Unsupported item type
- **WHEN** a client sends a Responses input item type that cannot be represented for the target provider
- **THEN** the client receives HTTP 400 naming that item type
- **AND** the request is not forwarded with the item removed

### Requirement: Conformance suite gates every release
A conformance suite SHALL run multi-turn thinking plus tool conversations for every model family over `openai-responses`, driven by pi's own clients through the proxy on the pinned LiteLLM version. Any failure MUST block the release and any LiteLLM update.

#### Scenario: Regression in a LiteLLM update
- **WHEN** a LiteLLM version bump breaks signature round-trip for Claude
- **THEN** the conformance suite fails and the update is not merged or released

### Requirement: Schema coverage meta-test
The suite SHALL include a meta-test that enumerates every item and content type in each supported dialect schema and fails when a type has no declared outcome (convert, passthrough, documented downgrade or explicit 400) and test.

#### Scenario: New type appears in a dialect
- **WHEN** a dialect schema gains a type without a declared outcome and test
- **THEN** the meta-test fails and names the uncovered type

### Requirement: Golden fixtures from real clients
The suite SHALL replay golden request and response fixtures recorded from real clients (including pi and Claude Code) and fail when the proxied result differs from the recorded expectation.

#### Scenario: Fixture mismatch
- **WHEN** a code or LiteLLM change alters the proxied output for a recorded fixture
- **THEN** the suite fails and shows the differing fields

### Requirement: Catalog and drift tests
The suite SHALL test the catalog conversion to LiteLLM's schema and SHALL check that the metadata exposed by `/v1/models` equals the metadata registered in LiteLLM, including after a model map reload on every worker.

#### Scenario: Exposed metadata drifts
- **WHEN** `/v1/models` reports a context window different from the one LiteLLM uses for that model
- **THEN** the drift test fails

### Requirement: Nightly direct-versus-proxy parity
A nightly job SHALL send the same requests directly to each provider and through the proxy and report any difference in returned items, reasoning or signatures.

#### Scenario: Parity difference found
- **WHEN** the proxied response for a request is missing an item present in the direct response
- **THEN** the nightly parity report flags the request and the missing item
