# Tasks

TDD for every task: write its test first, see it fail, then implement. Checks and test runs go to subagents.

## 1. Measure

- [ ] 1.1 Live harness `tests/integration/live_cache.py`: generalise the Claude spike helper (removed) to any provider and dialect, direct vs through KeyConnect, per-turn uncached/read/write table. Verify: re-run Claude gives the 0.98x result.
  Partly done: harness built (paths and names from env); mechanics verified on slot 2 against the fake (4 turns through the slot proxy, wire log, per-turn report). Open: the Claude re-run runs at the release gate on the merged build (no account on the test slot). How to run it: see "Running the live harness" below.
  At archive (2026-12-30): harness shipped; the Claude re-run on the merged build did not happen, not run.
- [ ] 1.2 Run it per provider with the user's accounts (claude, anthropic_api, zai_glm, chatgpt, copilot, openai_api, kimi, deepseek, gemini, openrouter); record results in design.md. Mistral: documented, not run.
  Open: runs at the release gate on the merged build (the user connects real accounts in a guided setup on the local stack).
  At archive (2026-12-30): not run.

## 2. Fix (only providers that failed 1.2)

- [x] 2.1 `needs_breakpoint` (D2): OpenRouter `anthropic/*`, Copilot `claude-*`, Z.ai per 1.2. Verify: L1 wire tests per upstream shape.
  Partly done: `prompt_cache.target()` + forms D2a; `test_prompt_cache.py` (6 new cases failed first) and `test_prompt_cache_wire.py` (OpenRouter Responses + Chat, Copilot chat) green. Open: the Z.ai decision runs at the release gate on the merged build (1.2: breakpoint only if Z.ai caches with `cache_control` and not without).
  At archive (2026-12-30): Z.ai gets no breakpoint; code unchanged.
- [x] 2.2 `prompt_cache_key` end to end (D3). Verify: L1 ChatGPT session id equals the key on every turn.
  Done: session header was already the key; the body field was filtered by LiteLLM (test failed), restored via `extra_body`; `test_chatgpt_session_id_is_the_prompt_cache_key_on_every_turn` green (Responses + Chat).
- [ ] 2.3 Gemini Code Assist session identifiers (per 1.2). Verify: L1 body carries them; live re-run.
  Partly done: `request.session_id` = GUID of the conversation key (failed first, then green in `test_code_assist_session_id_is_stable_per_conversation`). Open: live re-run runs at the release gate on the merged build (3.3).
  At archive (2026-12-30): live re-run not done; the special case itself is replaced in `align-conversation-id`.
- [x] 2.4 Byte-stable compat prefixes (D4). Verify: L1 two identical sends give identical upstream prefixes.
  Done: `test_compat_prefix_is_byte_stable_between_turns` (Messages + Chat) green on the current code (no fix needed); fails with a per-request nonce in the breakpoint (mutation check).
- [x] 2.5 Off switch `KEYCONNECT_PROMPT_CACHE` (D6, old name read). Verify: L1.
  Done: `test_off_switch_new_and_old_name` (6 cases; new name failed first).

## 3. Figures and guards

- [x] 3.1 Usage mapping (D5). Verify: L1 one case per provider usage shape.
  Done: `test_usage_cache.py` 7 shapes through LiteLLM; Kimi's top-level `cached_tokens` failed first, now read by `_usage`.
- [x] 3.2 L2 conformance per dialect on the fake provider: cache fields reach upstream, cached tokens reach the event.
  Done: `tests/conformance/test_prompt_caching.py` 5 cases on slot 2 (Claude 3 failed before the fix and the `fake-anthropic` test host, then green); Gemini goldens re-recorded for `session_id` (normalised); full conformance on slot 2: 215 passed, 2 skipped; integration subset (Gemini, KPI, routing, cache) 14 passed; plugin L1 640 passed.
- [ ] 3.3 Live re-run of 1.2 for every fixed provider: all pass 1.5x.
  Open: runs at the release gate on the merged build.
  At archive (2026-12-30): not run.

## 4. Docs

- [ ] 4.1 `docs/deploy.md` "Prompt caching": per-provider table (how it caches, measured result); docs-sync subagent.
  Partly done: section "Prompt caching" with the per-provider table (Claude 0.98x, the rest "Not yet"), architecture env rows, test example README; `ops/docs-impact.py` exits 0, `test_docs_site.py` 4 passed (docs-sync steps run by hand: no subagent tool in this session). Open: measured column after 1.2/3.3.
  At archive (2026-12-30): table shipped; measured column open.

## Running the live harness

`tests/integration/live_cache.py` runs against any KeyConnect (local staging, a test slot, the merged build). It needs
Docker with host networking. Nothing is fixed: options or env vars name the work dir, container, base URL, key and CA.

1. Pick a private work dir (`--dir` / `KC_LIVE_DIR`, made 0700; it holds pi's logins) and a container name
   (`--container` / `KC_LIVE_CONTAINER`; on a test slot the default is `$COMPOSE_PROJECT_NAME-live-pi`).
2. `--base-url` / `KC_LIVE_BASE_URL`: the address the browser uses (staging: `https://kc.localhost:8443`, plus
   `--ca-file "$(ops/staging.sh ca)"`; a test slot: `http://localhost:<KEYCONNECT_HTTP_PORT>`, the default there).
3. `live_cache.py up` builds the pi image and starts the container (the repo's `client/pi-provider` mounted).
4. In the web client connect the provider accounts, create an API key, store it in a 0600 file (`--key-file`).
5. Optional, for the 1.5x comparison: `docker exec -it <container> pi`, `/login` for each provider (pi's own login).
6. Per provider: `live_cache.py --key-file <file> run kc-<p> keyconnect/<model>`; optionally
   `live_cache.py run direct-<p> <pi provider>/<model>`; then `live_cache.py report kc-<p> [direct-<p>]` prints the
   per-turn table and PASS/FAIL (1.5x of direct; without a direct run: turns 2 to 4 read > 10,000 cached tokens).
   Copy the tables into design.md (1.2) and the measured column of `docs/deploy.md` "Prompt caching" (4.1).
7. `live_cache.py down`; delete the work dir.

