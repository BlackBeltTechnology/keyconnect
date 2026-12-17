# Tasks

TDD for every task: write its test first, see it fail, then implement. Checks and test runs go to subagents.

## 1. Measure

- [ ] 1.1 Live harness `tests/integration/live_cache.py`: generalise the Claude spike helper (removed) to any provider and dialect, direct vs through KeyConnect, per-turn uncached/read/write table. Verify: re-run Claude gives the 0.98x result.
  Partly done: harness built (paths and names from env); mechanics verified on slot 2 against the fake (4 turns through the slot proxy, wire log, per-turn report). Open: the Claude re-run needs a Claude login (no account on the slot).
- [ ] 1.2 Run it per provider with the user's accounts (claude, anthropic_api, zai_glm, chatgpt, copilot, openai_api, kimi, deepseek, gemini, openrouter); record results in design.md. Mistral: documented, not run.

## 2. Fix (only providers that failed 1.2)

- [ ] 2.1 `needs_breakpoint` (D2): OpenRouter `anthropic/*`, Copilot `claude-*`, Z.ai per 1.2. Verify: L1 wire tests per upstream shape.
  Partly done: `prompt_cache.target()` + forms D2a; `test_prompt_cache.py` (6 new cases failed first) and `test_prompt_cache_wire.py` (OpenRouter Responses + Chat, Copilot chat) green. Open: Z.ai waits for its 1.2 measurement.
- [x] 2.2 `prompt_cache_key` end to end (D3). Verify: L1 ChatGPT session id equals the key on every turn.
  Done: session header was already the key; the body field was filtered by LiteLLM (test failed), restored via `extra_body`; `test_chatgpt_session_id_is_the_prompt_cache_key_on_every_turn` green (Responses + Chat).
- [ ] 2.3 Gemini Code Assist session identifiers (per 1.2). Verify: L1 body carries them; live re-run.
  Partly done: `request.session_id` = GUID of the conversation key (failed first, then green in `test_code_assist_session_id_is_stable_per_conversation`). Open: live re-run (3.3).
- [x] 2.4 Byte-stable compat prefixes (D4). Verify: L1 two identical sends give identical upstream prefixes.
  Done: `test_compat_prefix_is_byte_stable_between_turns` (Messages + Chat) green on the current code (no fix needed); fails with a per-request nonce in the breakpoint (mutation check).
- [x] 2.5 Off switch `KEYCONNECT_PROMPT_CACHE` (D6, old name read). Verify: L1.
  Done: `test_off_switch_new_and_old_name` (6 cases; new name failed first).

## 3. Figures and guards

- [x] 3.1 Usage mapping (D5). Verify: L1 one case per provider usage shape.
  Done: `test_usage_cache.py` 7 shapes through LiteLLM; Kimi's top-level `cached_tokens` failed first, now read by `_usage`.
- [x] 3.2 L2 conformance per dialect on the fake provider: cache fields reach upstream, cached tokens reach the event.
  Done: `tests/conformance/test_prompt_caching.py` 5 cases on slot 2 (Claude 3 failed before the fix and the `fake-anthropic` test host, then green); Gemini goldens re-recorded for `session_id` (normalised); affected suites re-run green.
- [ ] 3.3 Live re-run of 1.2 for every fixed provider: all pass 1.5x.

## 4. Docs

- [ ] 4.1 `docs/deploy.md` "Prompt caching": per-provider table (how it caches, measured result); docs-sync subagent.
  Partly done: section "Prompt caching" with the per-provider table (Claude 0.98x, the rest "Not yet"), architecture env rows, test example README; `ops/docs-impact.py` exits 0, `test_docs_site.py` 4 passed (docs-sync steps run by hand: no subagent tool in this session). Open: measured column after 1.2/3.3.
