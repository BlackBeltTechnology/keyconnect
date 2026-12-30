## ADDED Requirements

### Requirement: Follow-up without its earlier turns refused
A Responses request that names a `previous_response_id` whose earlier turns can't be found SHALL be refused with a clear error. It MUST NOT be answered as if it were a new conversation.

#### Scenario: Provider without a Responses API
- **WHEN** a client sends only a new message and the `previous_response_id` of an answer by a chat-only provider, and prompts are not stored
- **THEN** it receives a 400 that names the previous response, and no provider is called

## MODIFIED Requirements

### Requirement: Provider refusal answered when every account refused
When every candidate account refused the model, the client SHALL receive the provider's own status, error type and message in its dialect, secrets scrubbed, never `keyconnect_no_room` or a replaced or redacted message, with a `Retry-After` up to the earliest end of the model's cooldowns. When a request reached at least one provider, every attempt failed and no account is left, the client SHALL likewise receive the last provider error instead of `keyconnect_no_room`. The scrubbed provider message SHALL be logged for operators.

#### Scenario: Only account refused the model
- **WHEN** the only Claude Max account serving `claude-haiku-5-5` answers 429 `rate_limit_error` "Error" without unified headers
- **THEN** the client receives 429 with type `rate_limit_error` and message "Error"
- **AND** a `claude-haiku-5-5` request within 30 seconds gets the same 429 with a `Retry-After` and no upstream call

#### Scenario: Overloaded provider
- **WHEN** the only account serving `claude-sonnet-5-5` answers 529 `overloaded_error` "Overloaded" on every attempt
- **THEN** the client receives 529 with type `overloaded_error` and message "Overloaded"

#### Scenario: Credit used up
- **WHEN** the only OpenAI account answers 429 `insufficient_quota`
- **THEN** the client receives 429 with the provider's message about its quota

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
