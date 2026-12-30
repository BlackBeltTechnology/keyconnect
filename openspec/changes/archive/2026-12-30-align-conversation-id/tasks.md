# Tasks

TDD: each test is written first and seen failing. Test stacks are taken down after use. Numbers in brackets are rows of
`test-plan.md`.

## 1. Record today's behaviour

- [x] 1.1 Prove that LiteLLM passes `litellm_session_id` from the pre-call hook to the provider in every dialect. Verify: sweep table in design.md. Done 2026-12-30: 136 providers asked, 123 fully covered, 4 partly, 9 sent nothing; the three handlers that use the id get it in all six combinations.
- [x] 1.2 Doubt review of this plan with two reviewers. Verify: every finding has a fate in design.md "Review".
- [x] 1.3 Record the pin keys 0.5.0 computes for pi Responses, Codex and Claude Code requests as literals (test-plan 8). Verify: green on the unchanged code. Done: literals in `test_conversation_id.py`.

## 2. One id

- [x] 2.1 `convkey`: the source order of D1 and D2, extending `server/plugin/tests/unit/test_routing.py` (test-plan 1, 2, 4, 6). Verify: new cases red, then green; 1.3 still green. Done: cases live in `test_conversation_id.py`; `test_routing.py` changed where a plain user id was a conversation.
- [x] 2.2 `hooks`: set `litellm_session_id` as in D3 and D4 (test-plan 3, 5, 7, 11). Verify: red, then green; `tests/integration/test_gateway_pins.py` and `test_gateway_faults.py` green. Done: 35 wire tests fail when the one line is taken out.

## 3. Handlers and credential check

- [x] 3.1 Code Assist reads `litellm_session_id`; remove its branch in `prompt_cache._session`, the `conv` argument and the unreachable second `kind is None`. Rewrite `test_code_assist_session_id_is_stable_per_conversation` to run through the pre-call hook. Verify: green, no provider name left for passing an id except D6. Done.
- [x] 3.2 ChatGPT's restored body field carries the id (D6), extending `test_prompt_cache_wire.py` (test-plan 10). Verify: red, then green. Done.
- [x] 3.3 Wire matrix over the four handlers in `test_prompt_cache_wire.py` (test-plan 9). Verify: red on the unchanged code for OpenCode and Fireworks, green now. Done.
- [x] 3.4 `keycheck`: random id per check, extending the keycheck unit tests in `server/api/tests/unit/accounts` (test-plan 12). Verify: red, then green. Done.

- [x] 3.5 pi package sends `session-id` (D9), extending `client/pi-provider-tests/test/unit/stream.test.ts` (test-plan 21); its README and changelog. Verify: red, then green. Done: red (1 of 142), then green.

- [x] 3.6 Refuse body fields that set provider headers (`extra_headers`, `provider_affinity_header`, a client's `provider_specific_header`). Verify: L1 and on the stack; Claude Code's own headers still pass. Done: also `organization` (code review).
- [x] 3.7 Credential check: chat models only, up to 4 over the price range, stop on an authentication error. Verify: red, then green. Done: also one 60 s limit for all tries and a stop on 402 (code review).
- [x] 3.8 Thinking level and cache key for providers outside the capability table (`_fit_params`). Verify: L1 red, then green. Done: xAI keeps its cache key over Responses (code review).
- [x] 3.9 `previous_response_id` unwrapped; token counting uses the request's headers. Verify: `test_conversation_id.py` on the stack. Done: the first version looked an answer up under another id than it was recorded; found by `test_sync_scope.py`, fixed.

## 4. Guards

- [x] 4.1 Strict mode of `tests/integration/fake_provider` (test-plan 13). Verify: with 2.x and 3.4 reverted, pi's request and the credential check fail as on 0.5.0. Done: `require_header`.
- [x] 4.2 Clients and shared accounts against the strict fake on a slot, in `tests/integration/test_gateway_pins.py` (test-plan 14, 15, 16). Verify: green, slot removed. Done: in `tests/conformance/test_conversation_id.py`, 17 passed.
- [x] 4.3 The sweep as `tests/conformance/provider_sweep.py` with an expectation file, from the throwaway version used for 1.1 (test-plan 17, 18), and a step on the built image in `release.yml`; `tests/conformance/test_workflow_gates.py` asserts the step. Verify: green on the image; the changed expectation file fails and names the provider. Done: `tests/conformance/test_provider_sweep.py`; the release already runs that folder on the built images, so no new step.

## 5. Docs and gates

- [x] 5.1 `docs/architecture.md` (one id, who sets it), `docs/deploy.md` (caching table, leave stored prompts off), `server/plugin/AGENTS.md`, `accounts/AGENTS.md`, `client/pi-provider/AGENTS.md`, `tests/conformance/AGENTS.md`; docs-sync subagent. Verify: `ops/docs-impact.py` exits 0, `test_docs_site.py` passes. Done: `ops/docs-impact.py` exits 0.
- [x] 5.2 `uv run pytest server ops/deploy`, integration and conformance on a slot, `openspec validate align-conversation-id --strict`, code review. Verify: all green, slot removed. Done: full suites in the release dry run 52760340017; code review done, 7 findings fixed.
