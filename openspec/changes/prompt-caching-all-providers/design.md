## Context

`compat/prompt_cache.py` (fix-claude-prompt-caching) adds Anthropic's top-level breakpoint for requests to
`api.anthropic.com`. Usage is read in `hooks.py` (`cached_tokens` or `cache_read_input_tokens`) into
`cache_read_tokens`. The catalog: claude, anthropic_api, zai_glm (`anthropic/*`), chatgpt (`chatgpt/*`), copilot
(`openai/*` on githubcopilot.com), openai_api, kimi (`openai/*` on api.kimi.com), deepseek, gemini
(`kc_gemini_code_assist`), mistral, openrouter.

## Decisions

- **D1 Measure first, then fix.** (Amended: no provider account was signed in on the test stack while the L1/L2 work
  ran, so the fixes for OpenRouter, Copilot, ChatGPT's body key and Code Assist were written test-first against the
  documented upstream behaviour (D2a, D3) and stay unverified live until 1.2/3.3; Z.ai stays without a breakpoint
  until measured.) Each provider's fix is written only after the live harness shows a miss, test
  first (an L1 wire test reproducing the missing field), so no speculative field reaches a provider that refuses it.
- **D2 Breakpoint by upstream, not by prefix.** `prompt_cache.target(kwargs)` decides from provider, model and host: Anthropic
  host; OpenRouter with an `anthropic/` model; Copilot with a `claude-` model; Z.ai only if the harness shows it
  caches with the field and not without. A request with its own breakpoints stays unchanged (4-breakpoint limit).
- **D2a Breakpoint forms (documented upstream behaviour, L1 wire tests).** OpenRouter: top-level `cache_control`
  (OpenRouter's automatic caching for Anthropic), sent as `extra_body.cache_control` because LiteLLM's OpenRouter path
  forwards `extra_body` into the body for both Chat Completions and its native Responses path. Copilot (`openai/*` chat
  completions on `*.githubcopilot.com`): `copilot_cache_control: {type: ephemeral}` on the first system message and the
  last message, the field VS Code Copilot Chat sends (2 of 4 breakpoints; the last one moves with the conversation).
  Over the Responses API the Copilot request has no chat messages and is left alone until 1.2 shows whether it caches.
  L2: the test stack's fake provider answers as Anthropic's host only under its alias `fake-anthropic`
  (`KEYCONNECT_TEST_PROMPT_CACHE_HOSTS`, honoured only with `KEYCONNECT_TEST_CLOCK=1`), so suites that reach it as
  `fake-provider` (GLM's Anthropic-compatible stand-in, goldens) keep seeing what a non-Anthropic host gets.
- **D3 Keep cache keys.** `prompt_cache_key` passes unchanged to OpenAI-style upstreams; LiteLLM's ChatGPT path maps it
  to the session id (verified in `llms/chatgpt/common_utils.py`) but its body allowlist
  (`llms/chatgpt/responses/transformation.py`) drops the field, while pi (`openai-codex-responses`) and the Codex CLI
  send it in the body too: the plugin puts it back through `extra_body` (LiteLLM merges it after the transform; L1
  wire test). Code Assist gets `request.session_id` = a GUID of the conversation key: the Gemini CLI sends one per
  session for implicit caching (gemini-cli #2871/#2886). The conversation key already pins one account per
  conversation.
- **D4 Byte-stable prefixes.** Compat additions (identity block, instructions) are constants; a test sends the same
  conversation twice and asserts identical upstream prefixes.
- **D5 Usage mapping.** `_usage()` reads every provider's cached field; DeepSeek `prompt_cache_hit_tokens`, Gemini
  `cachedContentTokenCount` (LiteLLM maps most to `prompt_tokens_details.cached_tokens`; the test pins each). Pinned
  through LiteLLM's transforms: OpenAI chat and Responses, OpenRouter, DeepSeek, Anthropic and Code Assist arrive
  mapped; Kimi's top-level `usage.cached_tokens` did not and is now read directly.
- **D6 Off switch** stays `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off`, renamed `KEYCONNECT_PROMPT_CACHE=off` with the old
  name still read.

## Risks

- A provider without a test account cannot be measured: the release checklist lists it as unmeasured and the user
  decides.
- Upstream caching changes without notice: the conformance test guards only KeyConnect's side.
