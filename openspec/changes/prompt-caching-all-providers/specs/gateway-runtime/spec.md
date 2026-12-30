## ADDED Requirements

### Requirement: Prompt caching on every provider
A conversation routed through KeyConnect to any catalog provider that caches prompts SHALL read the provider's cache
from its second turn and SHALL use at most 1.5 times the weighted input it uses sent directly. KeyConnect SHALL keep
cache fields (`cache_control`, `prompt_cache_key`) and the prompt prefix unchanged between turns, and SHALL add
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
- **THEN** the upstream request carries session id "s-1" and body `prompt_cache_key` "s-1" on every turn

#### Scenario: Gemini session
- **WHEN** two turns of one conversation go to a Google AI Pro account
- **THEN** both Code Assist requests carry the same `request.session_id`, and another conversation carries another

#### Scenario: Off switch
- **WHEN** the operator sets `KEYCONNECT_PROMPT_CACHE=off` (or the older `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off`)
- **THEN** KeyConnect adds no breakpoint and no cache routing field

#### Scenario: Stable prefix
- **WHEN** the same conversation is sent twice through Claude Code compat
- **THEN** the upstream bodies are identical up to the last message

#### Scenario: Provider without caching
- **WHEN** a request goes to a Mistral account
- **THEN** nothing is added and the KPI cache share is 0

### Requirement: One cache figure for every provider
KeyConnect SHALL record each provider's cached input tokens as `cache_read_tokens` in the request event.

#### Scenario: DeepSeek usage
- **WHEN** DeepSeek answers with `prompt_cache_hit_tokens` 12000
- **THEN** the request event records `cache_read_tokens` 12000

#### Scenario: Kimi usage
- **WHEN** Kimi answers with a top-level `usage.cached_tokens` 12000
- **THEN** the request event records `cache_read_tokens` 12000
