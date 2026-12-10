# protocol-conformance Specification

## Purpose
Guarantees that KeyConnect passes messages through without rewriting, impersonation, silent drops or lost thinking signatures, and that a conformance suite driven by pi's own clients proves this before every release and every LiteLLM update.

## Requirements

### Requirement: No prompt rewriting
The gateway SHALL forward request content as sent by the client. It MUST NOT add, remove, reorder or rewrite system messages, user messages, tool definitions or tool results, other than the dialect conversion LiteLLM performs for the target provider and the Claude Code identity block that Claude Code compat inserts on Claude subscription accounts (`gateway-runtime` "Claude Code compat for Claude subscriptions").

#### Scenario: Extra system messages kept
- **WHEN** a client sends a Responses request with two system messages and a tool result
- **THEN** the provider receives both system messages and the tool result in the original order
- **AND** no system message is added by KeyConnect

### Requirement: No client impersonation
KeyConnect MUST NOT add a client identity, system prompt, tool renaming, identifying headers or user agent, and MUST NOT run a client CLI (such as LiteLLM's Claude Code harness) to answer requests. Headers that LiteLLM's own provider implementation adds (the Anthropic OAuth beta header, the ChatGPT backend headers) are allowed. Exception: Claude Code compat on Claude subscription accounts (`gateway-runtime`). Anything else a provider requires is the harness's job (pi).

#### Scenario: Claude subscription request
- **WHEN** a pi request is routed to a Claude Pro/Max account
- **THEN** the provider request carries pi's system prompt and tools unchanged after Claude Code's identity block, no renamed tools and no headers added by KeyConnect beyond Claude Code compat's
- **AND** no Claude Code CLI process is started

#### Scenario: Anthropic API-key request
- **WHEN** a pi request is routed to an Anthropic API-key account
- **THEN** the provider request carries no Claude Code identity block, no `claude-cli` user agent, no `x-app` header and no `claude-code-20250219` beta

#### Scenario: ChatGPT subscription request
- **WHEN** a pi request is routed to a ChatGPT subscription account
- **THEN** every header beyond pi's request and the token comes from LiteLLM's ChatGPT provider and none from KeyConnect

### Requirement: Claude subscription acceptance test
An early acceptance test SHALL run pi with its KeyConnect extension against a Claude Max account through KeyConnect, end to end, with multi-turn thinking and tools. If Anthropic rejects it, the documented behaviour MUST be that Claude subscriptions work only from harnesses that add what Anthropic requires, recorded as a risk.

#### Scenario: pi with Claude Max end to end
- **WHEN** pi with its KeyConnect extension runs a 3-turn thinking plus tool conversation on a Claude Max account through KeyConnect
- **THEN** every turn is accepted, or the failure and Anthropic's error are recorded in the risk register and the documentation

### Requirement: Provider rejections passed through
When a provider rejects a request, the client SHALL receive the provider's error in the LiteLLM error envelope with the provider's HTTP status and message preserved. KeyConnect MUST NOT retry the request in a modified form to avoid the rejection.

#### Scenario: Anthropic rejects a subscription request
- **WHEN** Anthropic answers a Claude subscription request with HTTP 400 and message "invalid request"
- **THEN** the client receives HTTP 400 with that message
- **AND** no second request with altered content is sent

#### Scenario: Provider refuses with 403
- **WHEN** a provider answers HTTP 403 with message "plan does not include this model"
- **THEN** the client receives HTTP 403 with that message and no token refresh or retry is made

### Requirement: One endpoint, openai-responses for every model
Every model SHALL be usable through the `openai-responses` dialect at `https://<server>/v1` with the user's API key, unless its family is listed on the API access page as "use chat completions for <family>". A family that fails the `openai-responses` conformance run SHALL be listed that way until it passes. The KeyConnect pi package follows the same rule per model through the recommended API in `/v1/models`.

#### Scenario: Registration the page recommends
- **WHEN** the API access page shows setup for Codex, the OpenAI SDK or pi's manual `models.json` block
- **THEN** it uses this one `openai-responses` registration at `https://<server>/v1`

#### Scenario: Listed family served through an aggregator
- **WHEN** Kimi is listed for chat completions and a Kimi model is served through a provider no Kimi conformance run uses (for example an aggregator)
- **THEN** that model's recommended API stays `responses`, since no run measured it

#### Scenario: Same registration for every family
- **WHEN** pi is registered with `"api": "openai-responses"` and base URL `https://<server>/v1` and no family is listed
- **THEN** Claude, OpenAI, Gemini, DeepSeek and Kimi models all answer through that one provider entry

#### Scenario: Family fails the openai-responses run
- **WHEN** the Kimi family fails the `openai-responses` conformance run
- **THEN** the API access page lists "use chat completions for Kimi" until a later run passes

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
- **THEN** requests use `/v1/messages` and `/v1/messages/count_tokens`, both answer successfully, and thinking blocks with signatures round-trip unchanged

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
LiteLLM SHALL run with `drop_params: false` and `modify_params: false`, so it never silently removes or rewrites a parameter to make a provider accept a request. A parameter that is unsupported by the target and not on the ignorable-fields allowlist MUST be rejected with HTTP 400.

#### Scenario: Unsupported parameter
- **WHEN** a client sends a parameter the target provider does not support and that is not on the allowlist
- **THEN** the request is rejected with HTTP 400 naming the parameter instead of being sent without it

### Requirement: Ignorable Responses-only fields allowlist
A checked-in, documented allowlist SHALL name the Responses-only fields that a target can safely ignore (such as `store`, `include` and `prompt_cache_key`). Each listed field SHALL be passed or ignored explicitly per target and logged at debug level. Golden fixtures SHALL replay pi's exact request shapes for every family.

#### Scenario: pi request to Claude
- **WHEN** pi sends a Responses request with `store: false` and `prompt_cache_key` to a Claude model
- **THEN** the request is accepted, the fields are handled as the allowlist states and a debug log names them

### Requirement: Input types validated against a capability table
The pre-call hook SHALL check every input item and content type against a per-provider capability table owned by keyconnect-plugin, generated from the catalog plus a checked-in table and drift-tested. An unsupported type MUST be rejected with HTTP 400 naming the type, and the request MUST NOT be forwarded with the item removed.

#### Scenario: Unsupported input item type
- **WHEN** a client sends a Responses input item of type `computer_call_output` to a provider whose capability table lacks it
- **THEN** the client receives HTTP 400 naming `computer_call_output`
- **AND** nothing is sent to the provider

### Requirement: Output items never omitted
The plugin hooks SHALL forward output items unchanged. The deployment-level hooks note an item with no form in the client's dialect before LiteLLM's bridge drops it; the response MUST then end with the dialect's error of type `keyconnect_unrepresentable_item` (HTTP 502 when not streamed) naming the item type: `response.failed` or an error object for Responses, an `error` event for Messages, a final `data: {"error": {...}}` chunk for Chat Completions.

#### Scenario: Unrepresentable item in a Responses stream
- **WHEN** a provider returns an output item that has no form in the Responses dialect during a stream
- **THEN** the client's stream ends with a `response.failed` event naming that item type
- **AND** no later items are sent as if the response were complete

#### Scenario: Unrepresentable item in a Chat Completions stream
- **WHEN** the same happens on a `/v1/chat/completions` stream
- **THEN** the last chunk is `data: {"error": {...}}` naming the item type

#### Scenario: Unrepresentable item in a Messages stream
- **WHEN** a streamed `/v1/messages` answer from a Responses upstream contains 2 content blocks and then an item with no Messages form
- **THEN** the 2 blocks arrive and the stream ends with `event: error` of type `keyconnect_unrepresentable_item` naming the item type, with no `message_stop`

#### Scenario: Unrepresentable item without streaming
- **WHEN** a non-streaming `/v1/messages` response contains an item with no form in the Messages dialect
- **THEN** the client receives HTTP 502 with an error object of type `keyconnect_unrepresentable_item` naming the item type instead of a response without it

### Requirement: Conformance suite gates every release and LiteLLM update
The suite SHALL run multi-turn thinking plus tool conversations for every model family over `openai-responses`, driven by pi's own clients through the proxy on the pinned LiteLLM version. Recorded-fixture tests SHALL run on every pull request and every release; the live suite SHALL run before every merge of a LiteLLM bump, never in a release. Any failure MUST block the merge or release, except as defined for listed families below.

#### Scenario: Regression in a LiteLLM update
- **WHEN** a LiteLLM version bump breaks signature round-trip for Claude
- **THEN** the conformance suite fails and the update is not merged or released

### Requirement: Listed families gated on chat completions
For a family listed on the API access page as "use chat completions for <family>", `openai-responses` failures SHALL NOT block a merge or release; its chat completions run MUST pass instead.

#### Scenario: Listed family gated on chat completions
- **WHEN** the Kimi family is listed as "use chat completions for Kimi" and fails only its `openai-responses` run
- **THEN** the release is not blocked by that failure and Kimi's chat completions run must pass

### Requirement: Live suite accounts and flake policy
The live suite SHALL use dedicated low-tier subscription accounts and API-key accounts with a monthly spend cap. Its secrets SHALL live only in the protected GitHub environment `conformance-live` with a required reviewer, and Renovate pull requests SHALL run it only after that approval. A failing live test SHALL be retried twice before it counts as failed. During a provider outage a maintainer may merge with the `provider-outage` label, and the release notes SHALL record it.

#### Scenario: Renovate pull request waits for approval
- **WHEN** Renovate opens a LiteLLM bump pull request
- **THEN** the live suite does not start and no provider secret is exposed until a reviewer approves the `conformance-live` environment

#### Scenario: Flaky live test
- **WHEN** a live test fails once and passes on its first retry
- **THEN** the suite passes

#### Scenario: Provider outage
- **WHEN** a live test fails three times because the provider is down and a maintainer adds the `provider-outage` label
- **THEN** the pull request may be merged and the next release notes name the skipped provider

### Requirement: Routing touchpoint tests
The suite SHALL check on every LiteLLM bump that `router.set_custom_routing_strategy` still installs the KeyConnect strategy, that the router uses it for every request, that the strategy re-installs itself after a router rebuild, and, when gateway retry is enabled, that a retry re-invokes the strategy with the failed deployment excluded.

#### Scenario: Retry no longer re-invokes the strategy
- **WHEN** gateway retry is enabled and a bumped LiteLLM version retries on a deployment without calling the KeyConnect strategy
- **THEN** the touchpoint test fails and the bump cannot be merged

#### Scenario: Strategy no longer honoured
- **WHEN** a bumped LiteLLM version routes a request without calling the KeyConnect strategy
- **THEN** the touchpoint test fails and the bump cannot be merged

### Requirement: Schema coverage meta-test
The suite SHALL include a meta-test that enumerates every item and content type in each supported dialect schema and fails when a type has no declared outcome (convert, passthrough, documented provider error or explicit 400) and test.

#### Scenario: New type appears in a dialect
- **WHEN** a dialect schema gains a type without a declared outcome and test
- **THEN** the meta-test fails and names the uncovered type

### Requirement: Output-side drop tests gate releases
The suite SHALL include output-side tests, streaming and non-streaming, that check every output item type a provider can return reaches the client or ends the response with the dialect's error. These tests MUST run on every release and LiteLLM bump, not only nightly.

#### Scenario: Output item lost
- **WHEN** a change makes the proxy omit a provider's output item from the client stream
- **THEN** the output-side drop test fails and the release is blocked

### Requirement: Key management contract tests
The suite SHALL check on every LiteLLM bump that `/key/block` stops a key and `/key/unblock` restores it on every replica within 60 seconds, and that `/key/update` with a new `team_id` moves a key without changing its secret. A failure MUST block the bump (spike 2.12 passed, so no delete-and-re-issue fallback exists).

#### Scenario: Block no longer propagates
- **WHEN** a bumped LiteLLM version still accepts a blocked key on a second replica after 60 seconds
- **THEN** the contract test fails and the bump cannot be merged

#### Scenario: Team move changes the secret
- **WHEN** a bumped LiteLLM version returns a different key secret after `/key/update` with a new `team_id`
- **THEN** the contract test fails and the bump cannot be merged

### Requirement: Spend-log contract test
The suite SHALL include a contract test that checks LiteLLM's spend log entry for a known request carries the fields KeyConnect's cost cross-check reads (key, model, tokens and cost), and MUST fail the bump when they change.

#### Scenario: Spend log field renamed
- **WHEN** a bumped LiteLLM version no longer writes the token count field the cross-check reads
- **THEN** the spend-log contract test fails and the bump cannot be merged

### Requirement: Golden fixtures from real clients
The suite SHALL replay golden request and response fixtures recorded from real clients (including pi and Claude Code) and fail when the proxied result differs from the recorded expectation.

#### Scenario: Fixture mismatch
- **WHEN** a code or LiteLLM change alters the proxied output for a recorded fixture
- **THEN** the suite fails and shows the differing fields

### Requirement: Catalog and drift tests
The suite SHALL test the catalog conversion to LiteLLM's schema and SHALL check the capability table against the catalog. After a model map reload, for a fixed test caller, every model in that caller's `/v1/models` list SHALL have the same context window, max output, prices and reasoning flag as the cost map registered on every LiteLLM replica.

#### Scenario: Exposed metadata drifts
- **WHEN** `/v1/models` reports a context window different from the one a LiteLLM replica uses for that model
- **THEN** the drift test fails

### Requirement: Scripted protocol round-trip suite
The suite SHALL replay scripted pi-ai faux replies from the fake provider through KeyConnect to pi-ai in every routed dialect and family, plus seeded random conversations, LiteLLM's pinned-version provider cases and a fast plugin-level subset, and SHALL fail when what pi or the provider receives differs from what the other side sent, unless a documented clear error is returned. Every request MUST reach only the fake provider, never a real one.

#### Scenario: Signed thinking over several turns
- **WHEN** a scripted Claude reply with 3 signed thinking blocks and a tool call reaches pi over `openai-responses` and pi sends the next turn
- **THEN** pi holds the 3 signatures byte-identical
- **AND** the fake provider receives them byte-identical and in order

#### Scenario: Item the client dialect cannot carry
- **WHEN** a scripted reply holds an item with no form in pi's dialect
- **THEN** pi receives the documented `keyconnect_unrepresentable_item` error instead of a reply without the item

#### Scenario: Gemini thought signatures never fabricated
- **WHEN** pi replays 2 signed thinking blocks and a tool call to a Gemini Code Assist account
- **THEN** each thought part the provider receives carries its own signature byte-identical, in order
- **AND** no part carries a signature pi did not send

#### Scenario: Code Assist stream ends early
- **WHEN** a Code Assist stream sends an error event, or ends without a finish reason
- **THEN** pi receives an error, never a complete reply

#### Scenario: Request aimed at a real provider
- **WHEN** a suite deployment's `api_base` names a host other than the fake provider, or the fake's call log lacks a request the suite made
- **THEN** the guard test fails

### Requirement: Nightly direct-versus-proxy parity
A nightly job SHALL send the same requests directly to each provider and through the proxy and report any difference in returned items, reasoning or signatures.

#### Scenario: Parity difference found
- **WHEN** the proxied response for a request is missing an item present in the direct response
- **THEN** the nightly parity report flags the request and the missing item

### Requirement: The pi package is part of the conformance suite
The suite SHALL drive the KeyConnect pi package through the stack from the package's own test harness on its pinned pi: a stack leg (every family, plus a family listed through a test list, over chat completions) on every pull request and in the release gate, and a live Claude leg wherever the suite runs live, where Claude's thinking signatures arrive byte-identical across a multi-turn tool conversation.

#### Scenario: Claude through the package
- **WHEN** the suite runs a Claude thinking plus tool conversation through the package
- **THEN** Claude accepts every turn and the signatures it receives are byte-identical to those it produced

#### Scenario: Listed family through the package
- **WHEN** a family is listed for chat completions and the suite sends one of its models through the package
- **THEN** the request reaches `/v1/chat/completions` and answers
