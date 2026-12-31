## ADDED Requirements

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

## MODIFIED Requirements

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

### Requirement: Every offered provider is swept before a release
A release SHALL be stopped unless one request per offered provider, dialect and streaming mode, sent through the built LiteLLM image without network, gives the same upstream request with and without the conversation id, apart from the session header or body field named per provider in the test's expectation file. A provider, dialect and streaming mode that sends no request SHALL be named in that file with its reason. An offered provider that sends no request in any of them SHALL stop the release, unless the reason is the missing network of the check itself.

#### Scenario: LiteLLM update drops a header
- **WHEN** a new LiteLLM image no longer sends `x-session-affinity` to Fireworks
- **THEN** the sweep fails and names the provider, dialect and header

#### Scenario: New provider
- **WHEN** a new LiteLLM image adds a provider that sends the id in a header or body field not in the expectation file
- **THEN** the sweep fails until the file is updated in the same pull request
