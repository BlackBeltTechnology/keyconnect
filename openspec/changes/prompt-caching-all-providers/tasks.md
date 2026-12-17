# Tasks

TDD for every task: write its test first, see it fail, then implement. Checks and test runs go to subagents.

## 1. Measure

- [ ] 1.1 Live harness `tests/integration/live_cache.py`: generalise `live_claude_cache_spike.py` to any provider and dialect, direct vs through KeyConnect, per-turn uncached/read/write table. Verify: re-run Claude gives the 0.98x result.
- [ ] 1.2 Run it per provider with the user's accounts (claude, anthropic_api, zai_glm, chatgpt, copilot, openai_api, kimi, deepseek, gemini, openrouter); record results in design.md. Mistral: documented, not run.

## 2. Fix (only providers that failed 1.2)

- [ ] 2.1 `needs_breakpoint` (D2): OpenRouter `anthropic/*`, Copilot `claude-*`, Z.ai per 1.2. Verify: L1 wire tests per upstream shape.
- [ ] 2.2 `prompt_cache_key` end to end (D3). Verify: L1 ChatGPT session id equals the key on every turn.
- [ ] 2.3 Gemini Code Assist session identifiers (per 1.2). Verify: L1 body carries them; live re-run.
- [ ] 2.4 Byte-stable compat prefixes (D4). Verify: L1 two identical sends give identical upstream prefixes.
- [ ] 2.5 Off switch `KEYCONNECT_PROMPT_CACHE` (D6, old name read). Verify: L1.

## 3. Figures and guards

- [ ] 3.1 Usage mapping (D5). Verify: L1 one case per provider usage shape.
- [ ] 3.2 L2 conformance per dialect on the fake provider: cache fields reach upstream, cached tokens reach the event.
- [ ] 3.3 Live re-run of 1.2 for every fixed provider: all pass 1.5x.

## 4. Docs

- [ ] 4.1 `docs/deploy.md` "Prompt caching": per-provider table (how it caches, measured result); docs-sync subagent.
