## ADDED Requirements

### Requirement: LiteLLM gets the conversation id
KeyConnect SHALL set LiteLLM's `litellm_session_id` on every model request, in every dialect and for every provider, to a UUID derived from the caller's API key and the conversation key. It SHALL replace an id LiteLLM found or generated. Passing it on SHALL be left to the provider's handler: KeyConnect MUST NOT keep a list of providers or provider headers for it, apart from restoring the `prompt_cache_key` LiteLLM drops for ChatGPT, and MUST NOT turn on LiteLLM's session affinity.

#### Scenario: pi on a provider that requires a session
- **WHEN** pi sends two turns of a conversation to an OpenCode Go model
- **THEN** both upstream requests carry the same `x-opencode-session` and are answered

#### Scenario: Client without any id
- **WHEN** a plain OpenAI or Anthropic client sends two turns of one conversation without any id, and then a conversation with another first message
- **THEN** the two turns carry the same `x-opencode-session` and the other conversation another one

#### Scenario: Two people with the same id
- **WHEN** Ana and Ben send `prompt_cache_key` "my-app", and no session header, to the same shared OpenCode Go account
- **THEN** the upstream session ids differ

#### Scenario: Nothing of the client's id goes out
- **WHEN** a client sends `prompt_cache_key` "anna.schmidt@example.com", one with a line break, or one of 300 characters to an OpenCode Go model
- **THEN** `x-opencode-session` is a UUID, the same on every turn, and the request is answered

#### Scenario: Provider that wants no id
- **WHEN** the same request goes to a Groq account with and without a conversation id
- **THEN** URL, headers and body are identical

### Requirement: A client's own session fields stay
A session header or top-level `session_id` the client sent itself SHALL be left as sent, and the conversation SHALL be pinned by the same value.

#### Scenario: Client addresses the provider itself
- **WHEN** opencode sends `x-session-affinity` "0199-abc" to a Fireworks account
- **THEN** Fireworks receives "0199-abc" and the conversation is pinned by the same value

### Requirement: Every offered provider is swept before a release
A release SHALL be stopped unless one request per offered provider, dialect and streaming mode, sent through the built LiteLLM image without network, gives the same upstream request with and without the conversation id, apart from the session header or body field named per provider in the test's expectation file. A provider, dialect and streaming mode that sends no request SHALL be named in that file with its reason.

#### Scenario: LiteLLM update drops a header
- **WHEN** a new LiteLLM image no longer sends `x-session-affinity` to Fireworks
- **THEN** the sweep fails and names the provider, dialect and header

#### Scenario: New provider
- **WHEN** a new LiteLLM image adds a provider that sends the id in a header or body field not in the expectation file
- **THEN** the sweep fails until the file is updated in the same pull request

### Requirement: A request body cannot set provider headers
A request whose body has `extra_headers`, `organization`, `provider_affinity_header` or `provider_specific_header` SHALL be refused with 400 naming the field. The client's own HTTP headers are forwarded as before.

#### Scenario: Another organization on a shared account
- **WHEN** a member sends `extra_headers` with `openai-organization` in the body
- **THEN** the answer is 400 "extra_headers is not allowed in a request body. Send the header with the request." and nothing is sent to the provider

#### Scenario: Claude Code's own headers
- **WHEN** Claude Code sends `anthropic-beta` as an HTTP header
- **THEN** it reaches Anthropic

### Requirement: Fields every pi request has never fail a provider
For a provider outside KeyConnect's capability table, a thinking level LiteLLM's parameter list for the model lacks SHALL be passed to the provider, and a `prompt_cache_key` SHALL be left out when LiteLLM takes it for the model in neither its Chat Completions nor, for a Responses request, its Responses parameters.

#### Scenario: Thinking on OpenCode Go
- **WHEN** pi asks `opencode_go/glm-5.3` with thinking "low", "high" or "off"
- **THEN** OpenCode receives `reasoning_effort` "low", "high" or "none" and answers

#### Scenario: Cache key on a model served in Claude's format
- **WHEN** pi sends `prompt_cache_key` to `opencode_go/claude-haiku-5-5`
- **THEN** the request is sent without that field

## MODIFIED Requirements

### Requirement: Conversation key
The conversation key SHALL be, in order: the key recorded for a `previous_response_id` in KeyConnect's pin map (an unknown one is ignored for routing); a top-level `session_id`; `prompt_cache_key`; a client's session header (`session-id`, `session_id`, `x-opencode-session`, `x-session-affinity`, `x-claude-code-session-id`, `x-session-id`, `x-litellm-session-id`); the Anthropic `metadata.user_id` when it contains "session"; the session LiteLLM found or `metadata.session_id`, unless LiteLLM generated it or took it from `x-litellm-trace-id` or `x-parent-session-id`; else the API key and the first user message or `prompt`. A request with none of these SHALL be its own conversation. The strategy SHALL keep pins in the KeyConnect ledger. Which account a conversation starts on is defined by `share-requests`.

#### Scenario: Follow-up turn stays on its account
- **WHEN** a client sends a Responses request with the `previous_response_id` of a turn served by account A and A is still allowed for the caller
- **THEN** the request is routed to account A

#### Scenario: No explicit conversation key
- **WHEN** turn 2 of a conversation carries no `previous_response_id`, `prompt_cache_key`, session header or session in its metadata, has the same API key and the same first user message as turn 1, and turn 1 went to account A
- **THEN** turn 2 is routed to account A

#### Scenario: Unknown previous_response_id
- **WHEN** a request carries a `previous_response_id` that is not in KeyConnect's pin map and a `prompt_cache_key` pinned to account B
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

### Requirement: Prompt caching on every provider
A conversation routed through KeyConnect to any catalog provider that caches prompts SHALL read the provider's cache
from its second turn and SHALL use at most 1.5 times the weighted input it uses sent directly. KeyConnect SHALL keep
cache fields (`cache_control`, `prompt_cache_key`) and the prompt prefix the same on every turn, and SHALL add
Anthropic's breakpoint wherever the upstream needs `cache_control` for an Anthropic model and the request has none.

#### Scenario: Automatic cache provider
- **WHEN** pi sends a 4-turn conversation with 16,000 tokens of system prompt through KeyConnect to an OpenAI API, ChatGPT, Kimi, DeepSeek or Gemini account
- **THEN** turns 2 to 4 report cached input above 10,000 tokens

#### Scenario: Anthropic model on OpenRouter
- **WHEN** a request without `cache_control` is routed to `openrouter/anthropic/claude-sonnet-4.5`
- **THEN** the upstream body carries Anthropic's breakpoint and turn 2 reads the cache

#### Scenario: Anthropic model on Copilot
- **WHEN** a chat completions request without breakpoints is routed to a Copilot `claude-` model
- **THEN** the first system message and the last message carry `copilot_cache_control` `{"type": "ephemeral"}`

#### Scenario: Cache key kept
- **WHEN** pi sends `prompt_cache_key` "s-1" to a ChatGPT account
- **THEN** the upstream header `session_id` and the body's `prompt_cache_key` are both the conversation's `litellm_session_id`, the same on every turn

#### Scenario: Gemini session
- **WHEN** two turns of one conversation go to a Google AI Pro account
- **THEN** both Code Assist requests carry the same `request.session_id`, and another conversation carries another

#### Scenario: Off switch
- **WHEN** the operator sets `KEYCONNECT_PROMPT_CACHE=off` (or the older `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off`)
- **THEN** KeyConnect adds no breakpoint and sends no `prompt_cache_key` in ChatGPT's body; the conversation id is still passed

#### Scenario: Stable prefix
- **WHEN** the same conversation is sent twice through Claude Code compat
- **THEN** the upstream bodies are identical up to the last message

#### Scenario: Provider without caching
- **WHEN** a request goes to a Mistral account
- **THEN** nothing is added and the KPI cache share is 0
