# tests/conformance

Conformance: pi's own clients through the proxy, recorded fixtures by default, live in `conformance-live` (design D5).

| File | Purpose |
|---|---|
| `conftest.py` | Re-exports `kcfixtures`; puts this directory on `sys.path` (shared modules); `recorded(name, model)` loads `fixtures/<name>`; `pi_client(**payload)` runs `pi_client.mjs`. |
| `fixtures/openai-responses-text.json` | Seed Responses SSE stream (text). `MODEL` placeholder. Replaced by live recording in protocol-conformance group. |
| `package.json` | Pins `@earendil-works/pi-ai` 1.5.2 (pi's own client). |
| `pi_client.mjs` | Runs pi-ai `complete()` for one model/context from stdin; prints the AssistantMessage JSON. |
| `test_smoke.py` | Conformance exemplar: pi openai-responses → Caddy → LiteLLM → fake replay; checks pi's message and the upstream request (KeyConnect key). |
| `test_passthrough.py` | No prompt rewriting (4.4), 413/422 passed through (4.7), damaged signature forwarded unchanged and not stripped (4.10), redacted_thinking byte-identical (4.12), no parameter dropping + `store` allowlisted (4.15), unsupported input types 400 with 0 calls (4.17), every schema item type forwarded native / refused or bridged to Claude (`NATIVE_SHAPES`, 4.22). |
| `test_accounts_claude.py` | WP-accounts (6.34): Messages request to a Claude OAuth (`sk-ant-oat`) deployment: body unchanged (bar LiteLLM's explicit `stream: false`), Bearer token + LiteLLM OAuth beta/browser-access headers, no identity headers; client header forwarding xfail (LiteLLM does not forward). 3.39: same request through a throwaway plain LiteLLM (same image, plugin off, own config, `docker run --rm`) reaches the provider identical. `PlainLiteLLM(..., params)` takes other deployments (4.5). |
| `test_impersonation.py` | No client impersonation (4.5, E170): pi -> ChatGPT account (`chatgpt/*`, token as api_key) with the plugin on vs off (`PlainLiteLLM` with the same deployment): same header names, same values bar LiteLLM's per-request `session_id`, same body, no KeyConnect header. |
| `test_ignorable_log.py` | Ignorable fields (4.16, E181): pi's request shape with `include` + `prompt_cache_key` to Gemini: 200 at INFO (no debug line in the slot's LiteLLM log) and on `DebugReplica` (the slot's LiteLLM container cloned with `LITELLM_LOG=DEBUG`, `docker run --rm`) whose log names `include=pass`, `prompt_cache_key=pop`. Strict xfail: pi reasoning request to Gemini Code Assist (CustomLLM refuses `reasoning_effort`). |
| `test_golden_replay.py` | Golden fixtures per client and family (4.16, part of 4.2): every family has `fixtures/golden/<client>-<family>.json` for pi and the OpenAI SDK (streamed Responses); the turn-1 tool request replayed: provider request + the client's answer equal the fixture (tag/uuid-normalized). `KC_GOLDEN_RECORD=1` re-records. |
| `fixtures/golden/*.json` | Golden fixtures `<client>-<family>.json`: upstream path and body, client message (recorded against the fake provider). |
| `test_output_items.py` | Output items never omitted (4.19, E184): streamed `/v1/messages` to an `openai/*` deployment (upstream Responses) with an `image_generation_call` after 2 items must end with `event: error` naming it, no `message_stop` (strict xfail: needs the iterator hook); control stream ends normally. |
| `test_workflow_gates.py` | Workflow job graph (no stack): recorded conformance on every PR (4.23 PR half); strict xfails until WP-release wires them: conformance before `images`/`publish` on release tags (4.23), live suite before them (4.30), fork guard on `conformance-live` (4.31). |
| `schema_coverage.py` | `outcomes()` per schema item type and target class, `gaps(schema, declared, tested)`. |
| `test_schema_coverage.py` | Meta-test (4.22, E187): fixture case names untested + undeclared types; every SDK Responses item type has an outcome and a test. No stack. |
| `test_key_contract.py` | Key block/unblock on replica A effective on replica B within 60 s (4.24). |
| `test_live_policy.py` | Live flake policy (4.21, E186): the `conformance-live` pytest flags (`--reruns N`) on a scripted test: fail,fail,pass exits 0; three failures exit 1 after 3 attempts. No stack. |
| `test_spend_log_contract.py` | Spend-log contract (4.25, E190): installed LiteLLM Prisma `LiteLLM_SpendLogs` keeps the cross-check fields (key, model, tokens, spend, startTime); a renamed field is named. No stack. |
| `golden.py` | `diff` (field paths, `<path>: item order`), `check_replay`, `parity(request_id, direct, proxy)` (item types in order + signature presence; text ignored). |
| `test_golden_compare.py` | Golden replay diff lists `usage.output_tokens` and item order (4.26); parity ignores text, flags missing signature and reordered reasoning (4.28). No stack. |
| `streams.py` | Provider streams for the fake's `sse` replay: `claude_sse`/`claude_answer` (Anthropic Messages), `responses_sse`/`responses_text` (OpenAI Responses), `chat_sse`/`chat_answer` (Chat Completions with DeepSeek/Kimi `reasoning_content`). |
| `test_signatures.py` | Claude's 3 signed thinking blocks replayed with `store: false` reach Claude in order, byte-identical, streamed and non-streamed (4.9); signatures follow the conversation to a second Claude account, which answers or whose error reaches the client unchanged, 1 call to B (4.11). |
| `test_families.py` | pi `openai-responses` 2-turn tool conversation through one entry for Claude, OpenAI, Gemini (Code Assist), DeepSeek, Kimi, GLM (4.8); Gemini 3 tool turns over chat completions (4.13) and Claude chat with/without `thinking_blocks` (spec fallback); Kimi/DeepSeek reasoning carried as `reasoning_content` on the answering message over 3 turns (4.14). Real model ids where LiteLLM's model map must know a reasoning model. |
| `release_gate.py` | `blockers(results, listed)`: listed families gated on their chat run, others on `openai-responses`; CLI exits 1 when blocked (for the release workflow). |
| `test_release_gate.py` | Listed/unlisted Kimi gate cases (4.20, E185) and the CLI exit code. No stack. |
