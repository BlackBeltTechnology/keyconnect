# protocol-conformance Specification

## Purpose
Guarantees that KeyConnect passes messages through without rewriting, impersonation, silent drops or lost thinking signatures, and that a conformance suite driven by pi's own clients proves this before every release and every LiteLLM update.

## ADDED Requirements

### Requirement: No prompt rewriting
The gateway SHALL forward request content as sent by the client. It MUST NOT add, remove, reorder or rewrite system messages, user messages, tool definitions or tool results, other than the dialect conversion LiteLLM performs for the target provider.

#### Scenario: Extra system messages kept
- **WHEN** a client sends a Responses request with two system messages and a tool result
- **THEN** the provider receives both system messages and the tool result in the original order
- **AND** no system message is added by KeyConnect

### Requirement: No client impersonation
KeyConnect MUST NOT add a client identity, system prompt, tool renaming, identifying headers or user agent, and MUST NOT run a client CLI (such as LiteLLM's Claude Code harness) to answer requests. LiteLLM's own Anthropic OAuth beta header is allowed. Whatever a provider requires of a client is the client harness's job (pi).

#### Scenario: Claude subscription request
- **WHEN** a pi request is routed to a Claude Pro/Max account
- **THEN** the provider request carries no Claude Code system prompt, no renamed tools and no client headers added by KeyConnect
- **AND** no Claude Code CLI process is started

### Requirement: Provider rejections passed through
When a provider rejects a request, the client SHALL receive the provider's error in the LiteLLM error envelope with the provider's HTTP status and message preserved. KeyConnect MUST NOT retry the request in a modified form to avoid the rejection.

#### Scenario: Anthropic rejects a subscription request
- **WHEN** Anthropic answers a Claude subscription request with HTTP 400 and message "invalid request"
- **THEN** the client receives HTTP 400 with that message
- **AND** no second request with altered content is sent

### Requirement: One endpoint, openai-responses for every model
Every model SHALL be usable through the `openai-responses` dialect at `https://<server>/v1` with the user's API key. This is the registration the API access page shows and recommends for pi, Codex and the OpenAI SDK.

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
No placeholder or fabricated signature SHALL ever be sent upstream. An unsigned thinking block in a replay MUST be passed to the provider as-is, and the provider's error SHALL be returned in the LiteLLM error envelope with the provider's status and message preserved.

#### Scenario: Missing signature
- **WHEN** a client replays a Claude thinking block without its signature
- **THEN** the block is sent upstream without a signature and without a placeholder
- **AND** the client receives the provider's error status and message

### Requirement: Cross-account Claude signature test
The suite SHALL test a Claude conversation that moves between two Claude accounts with replayed signatures. If Anthropic rejects signatures from another account, the documented behaviour is that the conversation fails with the provider error; signatures MUST NOT be stripped silently.

#### Scenario: Conversation moves to a second Claude account
- **WHEN** turn 1 is served by Claude account A and turn 2, replaying A's signed thinking, is routed to Claude account B
- **THEN** either B accepts the turn, or the client receives Anthropic's error unchanged
- **AND** the signatures sent to B are byte-identical to those A produced

### Requirement: Native Anthropic Messages for Claude-only tools
`/v1/messages` SHALL be available for tools that speak only the Anthropic API (such as Claude Code) and SHALL pass Claude requests through natively, including thinking blocks and signatures.

#### Scenario: Claude Code against KeyConnect
- **WHEN** Claude Code uses `ANTHROPIC_BASE_URL=https://<server>` with a KeyConnect API key and a Claude model
- **THEN** requests use `/v1/messages` and thinking blocks with signatures round-trip unchanged

### Requirement: Chat completions as a documented fallback
`/v1/chat/completions` SHALL work for every model for tools that support nothing else. For Claude with thinking and tools, when the client does not replay `thinking_blocks`, the documented behaviour is that the provider's error is returned to the client.

#### Scenario: Claude tool turn without thinking_blocks
- **WHEN** a tool uses `/v1/chat/completions` with a Claude thinking model, gets a tool call, and sends the tool result without replaying `thinking_blocks`
- **THEN** the client receives the provider's error status and message
- **AND** the documentation for this dialect states this behaviour and recommends `openai-responses`

#### Scenario: Claude tool turn with thinking_blocks
- **WHEN** the same client replays the assistant message with its `thinking_blocks`
- **THEN** Claude accepts the next turn

### Requirement: Reasoning carried for non-Claude families
Over `openai-responses`, reasoning returned by non-OpenAI reasoning models SHALL be returned to the client and carried into the next turn in the form those models expect (merged onto the answering message for DeepSeek and Kimi).

#### Scenario: DeepSeek multi-turn reasoning with tools
- **WHEN** pi runs a multi-turn thinking plus tool conversation with a DeepSeek reasoning model over `openai-responses`
- **THEN** each turn is accepted and the previous reasoning is sent on the answering message

### Requirement: No parameter dropping in LiteLLM
LiteLLM SHALL run with `drop_params: false` and `modify_params: false`, so it never removes or rewrites a parameter to make a provider accept a request.

#### Scenario: Unsupported parameter
- **WHEN** a client sends a parameter the target provider does not support
- **THEN** the request is rejected with an error naming the parameter instead of being sent without it

### Requirement: Input types validated against a capability table
The pre-call hook SHALL check every input item and content type against a per-provider capability table owned by keyconnect-plugin, generated from the catalog plus a checked-in table and drift-tested. An unsupported type MUST be rejected with HTTP 400 naming the type, and the request MUST NOT be forwarded with the item removed.

#### Scenario: Unsupported input item type
- **WHEN** a client sends a Responses input item of type `computer_call_output` to a provider whose capability table lacks it
- **THEN** the client receives HTTP 400 naming `computer_call_output`
- **AND** nothing is sent to the provider

### Requirement: Output items never omitted
The streaming iterator hook SHALL forward output items unchanged. If an output item cannot be represented in the client's dialect, the stream MUST end with a typed error event naming the item type instead of omitting it.

#### Scenario: Unrepresentable output item
- **WHEN** a provider returns an output item that has no form in the client's dialect
- **THEN** the client's stream ends with an error event whose type names that item
- **AND** no later items are sent as if the response were complete

### Requirement: Conformance suite gates every release and LiteLLM update
The suite SHALL run multi-turn thinking plus tool conversations for every model family over `openai-responses`, driven by pi's own clients through the proxy on the pinned LiteLLM version. Recorded-fixture tests SHALL run on every pull request; the live suite SHALL run before every merge of a LiteLLM bump and before every release. Any failure MUST block the merge or release.

#### Scenario: Regression in a LiteLLM update
- **WHEN** a LiteLLM version bump breaks signature round-trip for Claude
- **THEN** the conformance suite fails and the update is not merged or released

### Requirement: Live suite accounts and flake policy
The live suite SHALL use dedicated test accounts with a monthly spend cap. A failing live test SHALL be retried twice before it counts as failed. During a provider outage a maintainer may merge with the `provider-outage` label, and the release notes SHALL record it.

#### Scenario: Flaky live test
- **WHEN** a live test fails once and passes on its first retry
- **THEN** the suite passes

#### Scenario: Provider outage
- **WHEN** a live test fails three times because the provider is down and a maintainer adds the `provider-outage` label
- **THEN** the pull request may be merged and the next release notes name the skipped provider

### Requirement: Routing touchpoint tests
The suite SHALL check on every LiteLLM bump that `router.set_custom_routing_strategy` still installs the KeyConnect strategy and that the router uses it for every request, including requests with LiteLLM affinity pins.

#### Scenario: Strategy no longer honoured
- **WHEN** a bumped LiteLLM version routes a request without calling the KeyConnect strategy
- **THEN** the touchpoint test fails and the bump cannot be merged

### Requirement: Schema coverage meta-test
The suite SHALL include a meta-test that enumerates every item and content type in each supported dialect schema and fails when a type has no declared outcome (convert, passthrough, documented provider error or explicit 400) and test.

#### Scenario: New type appears in a dialect
- **WHEN** a dialect schema gains a type without a declared outcome and test
- **THEN** the meta-test fails and names the uncovered type

### Requirement: Output-side drop tests gate releases
The suite SHALL include output-side tests that check every output item type a provider can return reaches the client or ends the stream with a typed error event. These tests MUST run on every release and LiteLLM bump, not only nightly.

#### Scenario: Output item lost
- **WHEN** a change makes the proxy omit a provider's output item from the client stream
- **THEN** the output-side drop test fails and the release is blocked

### Requirement: Golden fixtures from real clients
The suite SHALL replay golden request and response fixtures recorded from real clients (including pi and Claude Code) and fail when the proxied result differs from the recorded expectation.

#### Scenario: Fixture mismatch
- **WHEN** a code or LiteLLM change alters the proxied output for a recorded fixture
- **THEN** the suite fails and shows the differing fields

### Requirement: Catalog and drift tests
The suite SHALL test the catalog conversion to LiteLLM's schema, SHALL check that the list served by `/v1/models` equals the cost map registered in LiteLLM on every replica after a model map reload, and SHALL check the capability table against the catalog.

#### Scenario: Exposed metadata drifts
- **WHEN** `/v1/models` reports a context window different from the one a LiteLLM replica uses for that model
- **THEN** the drift test fails

### Requirement: Nightly direct-versus-proxy parity
A nightly job SHALL send the same requests directly to each provider and through the proxy and report any difference in returned items, reasoning or signatures.

#### Scenario: Parity difference found
- **WHEN** the proxied response for a request is missing an item present in the direct response
- **THEN** the nightly parity report flags the request and the missing item
