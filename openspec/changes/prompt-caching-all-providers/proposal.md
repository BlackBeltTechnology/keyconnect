## Why

fix-claude-prompt-caching makes Claude conversations through KeyConnect cost about what they cost sent directly (0.98x,
measured). Every other provider in the catalog is unmeasured: if KeyConnect drops a cache field, changes the prompt
prefix or switches the account between turns, each turn pays the whole context again and drains quota the same way.
The user requires prompt caching to work for every provider, and the next release ships only when all of them are
measured.

Research (official docs, unconfirmed items marked): OpenAI, ChatGPT (Codex backend), Kimi, DeepSeek and Gemini cache a
stable prefix automatically; OpenAI and ChatGPT use `prompt_cache_key` to route to the same cache (LiteLLM's ChatGPT
path turns it into the session id); Anthropic models on OpenRouter and probably on Copilot need `cache_control`;
whether Z.ai's Anthropic-compatible endpoint honours `cache_control` is unconfirmed; Mistral has no prompt caching.

## What Changes

- **Measured for every catalog provider:** a live harness (`tests/integration/live_cache.py`) runs the same 4-turn
  conversation (about 16k tokens of system prompt) directly with pi and through KeyConnect, per provider and dialect,
  and reports uncached input, cache read and cache write per turn. A provider passes when turns 2 to 4 read the cache
  and the weighted input through KeyConnect is at most 1.5x direct.
- **Fixes per provider, only where measured necessary:** breakpoint for Anthropic models wherever the upstream needs
  `cache_control` (OpenRouter `anthropic/*`, Copilot Claude models, Z.ai if it honours it); `prompt_cache_key` kept
  end to end; Gemini Code Assist sends the session identifiers the Gemini CLI sends; no KeyConnect change alters the
  prompt prefix between turns (compat blocks are byte-stable).
- **One cache figure:** every provider's cached-token field (`cache_read_input_tokens`, `cached_tokens`,
  `prompt_cache_hit_tokens`, `cachedContentTokenCount`) maps to `cache_read_tokens`, so KPIs show cache share for all.
- **Guard against regressions:** an L2 conformance test per dialect on the fake provider checks the cache fields reach
  the upstream and the cached tokens reach the KPI event.
- **Mistral:** documented as not caching (nothing to do).

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `gateway-runtime`: "Prompt caching on Anthropic requests" generalised to "Prompt caching on every provider".

## Impact

- `server/plugin/src/keyconnect_plugin/compat/prompt_cache.py`, `gemini_code_assist.py`, `hooks.py` (usage mapping).
- Tests: plugin L1 per provider shape; L2 conformance; live harness (needs one real account per provider, signed in
  on the test stack by the user).
- Docs: `docs/deploy.md` "Prompt caching" per provider table.
- Depends on fix-claude-prompt-caching (same module).

## Discipline Skills

`performance-optimization`, `systematic-debugging`, `observability-instrumentation`, `doubt-driven-review`
