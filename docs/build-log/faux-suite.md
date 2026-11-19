# Faux round-trip suite (protocol-conformance "Scripted protocol round-trip suite", tasks 4.33-4.41)

pi-ai faux scripts are rendered as provider wire formats, served by the fake provider, sent through KeyConnect
(Caddy, LiteLLM + plugin) and checked against what pi-ai receives. pi's next request is then checked against what
the provider receives. Only the fake provider is called. Every deployment's `api_base` is checked per family and
replica, every upstream request's `Host` per turn, and a request missing from the fake's log fails the case.
Everything ran on slot 1 alone: pi-ai one request at a time (`pi_batch.mjs`), pytest without workers.

## Parts and counts (final run, all green)

| Part | What | Cases | Where |
|---|---|---|---|
| 1 matrix (E5001, X501, X503) | 6 families (Claude, OpenAI, Gemini Code Assist, GLM, Kimi, DeepSeek) x 3 routed dialects (anthropic-messages, openai-responses, openai-completions) x streamed/non-streamed x 22 scenarios (text, 1-3 signed thinking blocks, empty / 60 kB / redacted thinking, 1-3 parallel tool calls, unicode and 200 kB arguments, 2-5 turn signature replay, length, cut stream, error mid-stream, 429/529 failover, unrepresentable item), plus Gemini without reasoning (`-plain`) | 545 + 6 host guards | `tests/conformance/test_faux_matrix.py` |
| 2 generator (E5002) | seeded random valid conversations; failing cases saved and replayed | PR 8, nightly 200, + 2 saved regressions | `faux_gen.py`, `fixtures/faux_regressions.json` |
| 3 LiteLLM cases (E5003) | literal Anthropic / Responses / Gemini answers from LiteLLM v1.109.1 tests (27 extracted, 24 carry text or a tool call) x 3 dialects x streamed (rendered + replayed) / non-streamed (sent as-is on its own wire) | 144 | `litellm_cases.py --refresh`, `fixtures/litellm_cases.json` (MIT subset with attribution) |
| 4 plugin-level (E5004) | the matrix's first turns in process (fake provider app on 127.0.0.1, LiteLLM SDK per dialect, plugin callback installed) for Claude, OpenAI, DeepSeek, Code Assist | 177 | `server/plugin/tests/unit/test_faux_roundtrip.py` |
| host guard (X502) | non-fake deployment, other host, missing request; L1 fixture current | 4 | `test_faux_guard.py` |
| bug wire tests (E5005) | GEM-1..6 with the exact wire | 13 | `server/plugin/tests/unit/test_gemini_code_assist_wire.py` |

Runtime on slot 1 (one stack, a laptop): PR subset (`KC_FAUX_N=8`, matrix fast slice of 87 streamed cases, 8
generated cases, 2 regressions, 24 LiteLLM cases on openai-responses, guards: 131 tests) **16 s**. Nightly
(`KC_FAUX_FULL=1 KC_FAUX_N=200`: 901 tests) **1 min 46 s**. Plugin-level subset (no stack) 11 s inside
`pytest server`.

Before the fixes: 551 tests in part 1, 483 passed and 68 were strict xfails, all Gemini Code Assist (GEM-1 52,
GEM-2 1, GEM-3 7, GEM-4 6, GEM-5 2; a case is counted under the first bug it hits). The 499/440 count of the paused
WIP run did not include the 52 `-plain` cases. After the fixes the xfail marks are removed (`BUGS = {}`).

Harness findings while building parts 2-3 (not product bugs): renderers assumed every thinking block is signed
(LiteLLM's cases have unsigned ones); pi keeps an empty Responses summary as `"\n\n"`; LiteLLM's test answers are
partial, so missing fields come from the rendered answer; one fixture with a tool call says `end_turn` (sent as
`tool_use`); one has a `null` output text (not extracted); thinking-only answers are refused loudly by the
empty-output guard (spike 2.14), so they are not replayed. Also: run with `KC_STACK_UP=1`. Without it the session
fixture runs `compose up --build`, which rebuilds and recreates LiteLLM in the middle of a run.

## Bugs

### GEM-1: `developer` message -> LiteLLM 500, no upstream call (52 cases)

- Wire: pi with reasoning on `openai-completions` sends `{"role": "developer", "content": "Be exact. ..."}`. On
  `openai-responses` it sends the same message as the first `input` item. KeyConnect answered 500
  `litellm.APIConnectionError: Invalid Message passed in - {'role': 'developer', ...}. File an issue`, and the fake
  received 0 requests.
- Cause: LiteLLM turns `developer` into `system` in its provider configs before the transform
  (`main.py:6023`, `BaseConfig.translate_developer_role_to_system_role`). The custom-provider path skips that step,
  and `transform_request_body` only knows `user`/`system`/`assistant`/`tool`
  (`llms/vertex_ai/gemini/transformation.py:779, 1020`). Our provider called it directly
  (`gemini_code_assist.py:114`, before the fix).
- Fix: `_developer_as_system` runs LiteLLM's own `VertexGeminiConfig.translate_developer_role_to_system_role` before
  the body transform. This is the dialect conversion LiteLLM performs for its Gemini provider, so "No prompt
  rewriting" allows it. The touchpoint is listed in architecture.md section 5 and `test_touchpoints.py`.

### GEM-2: 3 signed thought parts -> one thinking block with the last signature (`/v1/messages` stream)

- Wire: 3 Code Assist events, each `{"text": "thought n", "thought": true, "thoughtSignature": S_n}`. pi got one
  thinking block `"thought 0thought 1thought 2"` with signature `S_2`. `S_0` and `S_1` were lost.
- Cause: `_stream_signatures` (`gemini_code_assist.py:92-100`) mirrored each signature into `thinking_blocks` with
  no `index`. LiteLLM's adapter treats consecutive thinking chunks without an index as one block and keeps only the
  last held signature (`llms/anthropic/messages/adapters/streaming_iterator.py:515-536, 1559-1566`).
- Fix: `_Thoughts.mark` numbers thought blocks per stream. Each signed part closes its block, and a later thought
  opens the next index, so each signature stays on its own block. Pieces of one thought stay together.

### GEM-3: replayed signature not on its thought part; fabricated signature on the function call

- Wire (pi -> KeyConnect, anthropic-messages): assistant `[thinking("first I look it up", S), tool_use(lookup)]`.
  Provider received `[{"thought": true, "text": "first I look it up"}, {"function_call": ..., "thoughtSignature":
  "c2tpcF90aG91Z2h0X3NpZ25hdHVyZV92YWxpZGF0b3I="}]`, which is base64 `skip_thought_signature_validator`, LiteLLM's
  placeholder. Over openai-responses the result was the same (the reasoning item's `encrypted_content` carries the
  thinking blocks).
- Cause: `_carry_signatures` (`gemini_code_assist.py:76-86`) put replayed signatures into
  `provider_specific_fields.thought_signatures`. LiteLLM only attaches those to a plain-text part. It builds one
  unsigned thought part from `reasoning_content` (`transformation.py:870-872`) and puts the placeholder on unsigned
  function calls (`litellm_core_utils/prompt_templates/factory.py:1344`).
- Fix: `_replay_thoughts` rebuilds, per run of assistant messages, one thought part per thinking block with its own
  signature, byte-exact and in order. It removes the placeholder wherever it appears, so no signature is ever
  fabricated. The suite's `fabricated` check fails on any upstream `thoughtSignature` pi did not hold. Consequence:
  a Gemini 3 tool-call replay from a client that holds no signature (chat completions) now gets Gemini's own error
  instead of a made-up signature.

### GEM-4: mid-stream error event and cut stream reach pi as complete replies

- Wire: `data: {"response": {...first block...}}` then `data: {"error": {"code": 500, "message": "faux upstream
  failure mid-stream"}}`. Or the stream ends after a part without `finishReason`. pi got `stopReason: "stop"` and
  silently truncated text.
- Cause: `astreaming` read every event as `json.loads(...).get("response") or {}` (`gemini_code_assist.py:194`). An
  error event became an empty event, and the end of the stream was never checked.
- Fix: an `{"error": ...}` event raises `CustomLLMError` with the provider's status and message. A stream that ends
  without `finishReason` raises 502 "Code Assist stream ended without a finishReason (cut off)". pi receives an
  error with the provider's message, the same shape as the other families' cut streams.

### GEM-5: 429/529 on account A not failed over over `/v1/responses` (2 cases)

- Wire: account A answers `429 {"type":"error","error":{"type":"rate_limit_error",...}}`. pi got
  `rate_limit_exceeded`, and the fake saw 1 request (to A).
- Cause: LiteLLM calls `CustomLLM.astreaming` from its executor thread and wraps the async generator at once
  (`main.py:922, 5346-5373`). The request was only sent on the first `__anext__`. The chat router reads the first
  chunk itself (`router_python_core.py:5049-5057`), so chat failed over. The Responses router does not, so the 429
  surfaced while iterating, after routing (`gemini_code_assist.py:160-194`, before the fix).
- Fix: `astreaming` opens the stream on the proxy loop (`bind_loop()` from `KeyConnectHandler.start()`, through
  `asyncio.run_coroutine_threadsafe`) and checks the status before LiteLLM's call returns. An error is raised by the
  call, and the router retries on account B. When it is called on the loop itself (or no loop is bound), it keeps
  the old lazy behaviour.

### GEM-6 (found by the generator): signed empty thought -> pi keeps the signature twice

- Wire: `{"text": "", "thought": true, "thoughtSignature": S}` then text. KeyConnect sent pi
  `content_block_start {"type":"thinking","thinking":"","signature":S}` and then `signature_delta S`. pi keeps
  `S+S` (298 chars). Saved regressions: `gen-s83392183-83`, `gen-s83392183-151`.
- Cause (LiteLLM): `LiteLLMAnthropicMessagesAdapter.translate_streaming_openai_chunk_to_anthropic_content_block`
  (`llms/anthropic/messages/adapters/transformation.py:1750-1763`) seeds the block start with the chunk's signature.
  `_translate_streaming_openai_chunk_to_anthropic` then emits the same signature as `signature_delta`. For
  non-empty thoughts `_defer_signature` splits the chunk, so the start is unsigned. An empty thought passes whole.
- Fix (parent decision (a)): `signature_guard.py`, installed at hooks import like `thinking_guard`, opens every
  thinking block with signature `""`. This is an internal touchpoint: architecture.md section 5,
  `test_touchpoints.py`, L1 test with the wire. The suite now also requires pi's Claude/Gemini signatures to be
  equal to the sent ones, not only to contain them.
- Upstream report text (for BerriAI/litellm): "`/v1/messages` adapter doubles a thinking signature: when a
  streamed chunk that opens a thinking block already carries its signature (e.g. a Gemini thought part with empty
  text and a `thoughtSignature`), `translate_streaming_openai_chunk_to_anthropic_content_block` puts the signature
  into `content_block_start` and `_translate_streaming_openai_chunk_to_anthropic` sends it again as
  `signature_delta`. Anthropic clients concatenate both, so the next turn's signature is invalid. Anthropic's own
  streams open thinking blocks with `signature: ""`. Seen in v1.109.1."

## Next steps

None open. A new bug found by the suite gets a `BUGS` entry in `faux_cases.py` (strict xfail) until fixed.
