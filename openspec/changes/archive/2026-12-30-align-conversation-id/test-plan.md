# Test plan

Levels: L1 `server/*/tests/unit` (pytest, no stack), L2 `tests/integration` and `tests/conformance` (test slot), gate =
release workflow on the built image.

| # | Class | Technique | Level | Disposition | Input | Trigger | Observable |
|---|---|---|---|---|---|---|---|
| 1 | edge | decision table | L1 | automated | one request per source of D1, and pairs of neighbouring sources with different values | `convkey` resolves | the earlier source wins; `x-client-request-id` and `x-parent-session-id` never decide, also when alone |
| 2 | edge | decision table | L1 | automated | `metadata.user_id` as "anna", as `user_x_account_y_session_z`, as Claude Code's JSON with `session_id` | `convkey` resolves | "anna" is ignored, both others decide |
| 3 | edge | EP + BVA | L1 | automated | `prompt_cache_key` of 1, 64, 300 characters, with `\n`, with "@", non-ASCII | hook runs | `litellm_session_id` matches the UUID pattern, equal on two runs |
| 4 | edge | EP | L1 | automated | no user message: `input` as string, as list of strings, empty; `prompt` only | hook runs twice | string, list and `prompt`: same id both times; empty: two different ids |
| 5 | error | state | L1 | automated | `litellm_session_id_generated` true in `metadata` or `litellm_metadata` | hook runs, OpenCode call on the wire | header is KeyConnect's UUID, not LiteLLM's |
| 6 | edge | state | L1 | automated | `data` as LiteLLM's `add_litellm_data_to_request` builds it (called, not hand-made), Chat and Messages: new `x-litellm-trace-id` per turn beside a session header, beside `metadata.session_id`, and alone | two turns; then another session with the same first message | same id on both turns; another id for the other session where a session was sent |
| 7 | security | EP | L1 | automated | two API keys, same `prompt_cache_key` | hook runs | two ids, neither contains the client's text |
| 8 | regression | golden | L1 | automated | pi Responses, Codex, Claude Code requests as recorded | pin key before and after the change; the UUID | the literal pin keys recorded on 0.5.0 are still used; the UUID equals a literal in the test |
| 9 | wire | matrix | L1 | automated | OpenCode Go (chat, messages, responses model), Fireworks, ChatGPT, Code Assist; 3 dialects; streamed or not; two turns | request through plugin and LiteLLM to the recording fake | literal header or field name of each provider carries the same UUID on both turns |
| 10 | wire | EP | L1 | automated | ChatGPT with and without `prompt_cache_key` | as 9 | with: body field equals the header; without: no body field |
| 11 | wire | EP | L1 | automated | top-level `session_id` "mine"; `metadata.session_id` "m"; own `x-session-affinity` "0199-abc" | OpenCode; OpenCode; Fireworks | header "mine"; header a UUID; header "0199-abc"; each pinned by that value |
| 12 | error | fault injection | L1 | automated | credential check | check, then deployment created | the check's `litellm_params` have a UUID, the stored deployment has none, two checks have two ids |
| 13 | error | fault injection | L2 | automated | fake in strict mode; client sends `x-session-affinity` but LiteLLM no `x-opencode-session` | request to the fake | 400 `MissingSessionID` |
| 14 | flow | state | L2 | automated | strict fake, OpenCode Go key | connect, then two turns from pi, Codex, Claude Code, opencode, plain OpenAI and plain Anthropic client | connected; all answered; same header on both turns, different per conversation |
| 15 | flow | state | L2 | automated | a gifted account used by two people with the same `prompt_cache_key` | one turn each | two upstream sessions; each pinned by their own key |
| 16 | flow | state | L2 | automated | Responses turn, then a turn with only `previous_response_id` | within the hour | same account, same upstream id |
| 17 | release | combinatorial | gate | automated | every offered provider, plus OpenCode at a custom address, x 3 dialects x streamed or not, with and without id, no network | sweep on the built image | requests equal except the expected headers; combinations without a request are named with a reason |
| 18 | release | mutation | L2 | automated | expectation file with Fireworks' header renamed | sweep comparison on recorded data | fails and names provider, dialect, header |
| 21 | client | EP | L1 (`client/pi-provider-tests`) | automated | pi session "0199-abc", Chat and Responses models, cache on and off; no session | package sends a request | `session-id` "0199-abc" in all four; absent without a session |

New infra: strict mode of the fake provider (13), the sweep (17).
