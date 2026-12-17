## Context

`compat/prompt_cache.py` (fix-claude-prompt-caching) adds Anthropic's top-level breakpoint for requests to
`api.anthropic.com`. Usage is read in `hooks.py` (`cached_tokens` or `cache_read_input_tokens`) into
`cache_read_tokens`. The catalog: claude, anthropic_api, zai_glm (`anthropic/*`), chatgpt (`chatgpt/*`), copilot
(`openai/*` on githubcopilot.com), openai_api, kimi (`openai/*` on api.kimi.com), deepseek, gemini
(`kc_gemini_code_assist`), mistral, openrouter.

## Decisions

- **D1 Measure first, then fix.** Each provider's fix is written only after the live harness shows a miss, test
  first (an L1 wire test reproducing the missing field), so no speculative field reaches a provider that refuses it.
- **D2 Breakpoint by upstream, not by prefix.** `needs_breakpoint(kwargs)` decides from provider, model and host: Anthropic
  host; OpenRouter with an `anthropic/` model; Copilot with a `claude-` model; Z.ai only if the harness shows it
  caches with the field and not without. A request with its own breakpoints stays unchanged (4-breakpoint limit).
- **D3 Keep cache keys.** `prompt_cache_key` passes unchanged to OpenAI-style upstreams; LiteLLM's ChatGPT path maps it
  to the session id (verified in `llms/chatgpt/common_utils.py`). The conversation key already pins one account per
  conversation.
- **D4 Byte-stable prefixes.** Compat additions (identity block, instructions) are constants; a test sends the same
  conversation twice and asserts identical upstream prefixes.
- **D5 Usage mapping.** `_usage()` reads every provider's cached field; DeepSeek `prompt_cache_hit_tokens`, Gemini
  `cachedContentTokenCount` (LiteLLM maps most to `prompt_tokens_details.cached_tokens`; the test pins each).
- **D6 Off switch** stays `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off`, renamed `KEYCONNECT_PROMPT_CACHE=off` with the old
  name still read.

## Risks

- A provider without a test account cannot be measured: the release checklist lists it as unmeasured and the user
  decides.
- Upstream caching changes without notice: the conformance test guards only KeyConnect's side.
