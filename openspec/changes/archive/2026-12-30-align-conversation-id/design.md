# Design

## Facts (LiteLLM 1.109.1, source in the 0.5.0 image, read 2026-12-30)

- `add_litellm_data_to_request` runs before `async_pre_call_hook`: in the hook, LiteLLM's own id is already in
  `data["litellm_session_id"]` or absent.
- LiteLLM's header sources (`proxy/litellm_pre_call_utils.py`, `get_chain_id_from_headers`): `x-litellm-trace-id`,
  `x-litellm-session-id`, any `x-<vendor>-session-id`, `session-id` / `session_id` / `thread-id` / `conversation_id` from
  Codex only, `x-session-id`. After that the session part of Anthropic's `metadata.user_id`, Bedrock request metadata and
  W3C baggage. A caller's `metadata.session_id` is resolved later and only when `litellm_session_id` is empty.
- `x-<vendor>-session-id` also matches opencode's `x-parent-session-id`, so LiteLLM gives a subagent its parent's id.
- Consumers read it through `litellm_core_utils/provider_affinity.py` and ignore it when `metadata` or
  `litellm_metadata` carries `litellm_session_id_generated` (set only by `missing_session_id: generate`; we don't set it).
- Services with sessions of their own (Bedrock agents and AgentCore, Vertex agent engine, Langflow) read `session_id` or
  `sessionID` from the request parameters, not `litellm_session_id`. Setting only the latter does not reach them.
- `llms/chatgpt` uses the caller's `litellm_session_id` first, then `prompt_cache_key`, for its `session_id` header.
- `/health/test_connection` merges the request's `litellm_params` over the configured ones and calls the model with them;
  no hook runs.
- OpenCode refuses a request without `x-opencode-session`. LiteLLM sends it for `litellm_session_id`, not for
  `prompt_cache_key`.
- pi sends `session-id`, `x-client-request-id` and `prompt_cache_key` over Responses. Over Chat Completions it sends no id
  unless a model sets `sendSessionAffinityHeaders`; our pi package does not (`client/pi-provider/src/models.ts`), although
  it uses Chat for models that recommend it. Over `anthropic-messages` it sends none.
- LiteLLM forwards a client's `x-*` headers and `anthropic-beta` to the provider, not `session-id`.

## Sweep over every provider (2026-12-30)

The 0.5.0 LiteLLM image, no network, dummy credentials, outgoing requests recorded. Every provider of the 0.5.0
catalog (136) with up to 6 of its models (OpenCode Go and ChatGPT: all), 430 models; Chat Completions, Responses and
Messages, streamed and not; twice without an id and once with `litellm_session_id` set in the pre-call hook.

| Result | Providers |
|---|---|
| Gets its session header in all three dialects, streamed and not | `opencode_go` (`x-opencode-session`), `fireworks_ai` (`x-session-affinity`), `chatgpt` (`session_id`); also OpenCode connected as "Other (OpenAI-compatible)", OpenAI or Anthropic with an `opencode.ai` address |
| Request identical with and without the id (URL, headers, body, status) | the other 124 that sent a request; `gemini` among them, because our handler does not read the id yet (task 3.1) |
| No request in any dialect, with or without the id | 9: `fal_ai` (takes one user message only), `triton` (our dummy address), and the 7 in "Found on the way" |

Covered in all six combinations: 123 of 136. Partly, with and without the id alike: `bytez`, `oci`, `custom`, `v0`.

So no bridge loses the id for the three handlers that use it, and nothing changes for the others. What the sweep cannot
show: the 9 providers without a request; and a provider that requires an id LiteLLM does not know about. Today OpenCode is the only known case.

## `provider_affinity_header`, tested and not used (2026-12-30)

LiteLLM's deployment setting that names the header for `litellm_session_id`. Same sweep, up to 2 models per provider,
the setting on every deployment, once with an id and once without:

- 100 of the 124 providers that sent a request carried the header in every format. Without an id it is never sent.
- 17 that serve Messages natively (Claude, Anthropic API, Z.ai, DeepSeek, MiniMax, ...) lose it on `/v1/messages`:
  `llm_http_handler.py` applies it only when LiteLLM has a default header for the address, so only for OpenCode.
- 7 never send it: `amazon_nova`, `gemini` (our handler), `maritalk`, `nlp_cloud`, `oobabooga`, `petals`, `replicate`.
- On `opencode_go` it replaces `x-opencode-session`, so a wrong value would break OpenCode.
- Header names for authentication, cookies and transport are refused when the deployment is created.
- `litellm_params` of the credential check: not tested, the endpoint needs a database.

Decision: not needed by any provider we know. It is the way in, as data in a provider definition, if another provider turns out
to want an id. It would not cover native Messages until LiteLLM fixes the point above.

## Decisions

- **D1 KeyConnect settles the id and LiteLLM gets it, always.** `convkey` keeps today's order, so pins survive the
  upgrade: the id recorded for a known `previous_response_id`; a top-level `session_id`; `prompt_cache_key`; the client's
  session headers (`session-id`, `session_id`, `x-opencode-session`, `x-session-affinity`, `x-claude-code-session-id`,
  `x-session-id`, `x-litellm-session-id`); Anthropic's `metadata.user_id` when it contains "session"; what LiteLLM found
  (`litellm_caller_session_id`, which it keeps when a trace header displaced a session, else `litellm_session_id`, else
  `session_id`, in `metadata` or `litellm_metadata`), unless generated or equal to `x-litellm-trace-id` or
  `x-parent-session-id`; else the first user message, or the text of `prompt`.
  In the hook LiteLLM has already written its id into both of the last fields, so a client's own value there cannot be
  told apart from LiteLLM's. That is why they are one source with one exclusion, and why it comes late.
  Rejected: LiteLLM's id first. It gives opencode's subagents their parent's id, drops ids under 8 characters or with a
  dot, and loses the session when a trace header is present. Those are regressions against today's pins.
  This is a list of what clients send, in one place. LiteLLM's last place in it means a client that only LiteLLM knows
  works without a change here.
- **D2 Two sources change.** `x-client-request-id` goes: OpenAI documents it as unique per request. pi sends the same
  value as `prompt_cache_key`, which comes first, so its pins stay. `metadata.user_id` counts
  only when it names a session: a plain SDK puts a person there, which would make all their conversations one.
- **D3 The value** is a UUID made from SHA-256 over the API key's hash and the conversation key. One format fits every
  provider. KeyConnect puts no client text into a header, so length, line breaks and names need no rules; without the
  key's hash nobody can guess it back; two people on one shared account can send the same `prompt_cache_key` and still
  have two sessions.
- **D4 One place.** `hooks.async_pre_call_hook` overwrites `data["litellm_session_id"]` and removes LiteLLM's
  "generated" mark from `metadata` and `litellm_metadata`. Nothing else is touched: on Chat Completions LiteLLM's
  metadata and the client's are the same field. The parts of LiteLLM that read `metadata.session_id` alone (session
  budgets, adaptive routing) are not configured here.
  Pins stay `kc:pin:{key_hash}:{conv_hash}`. LiteLLM's session affinity stays off (`test_gateway_faults.py`).
- **D5 Code Assist** takes `request.session_id` from `litellm_session_id` in its own handler. That is a provider handler
  doing its job, like LiteLLM's OpenCode one; `_session` loses the branch and `apply` its `conv` argument.
- **D6 ChatGPT's body field.** LiteLLM drops `prompt_cache_key` from ChatGPT's body and KeyConnect restores it. ChatGPT's
  own client sends the same value in header and body, so the restored field carries the conversation id too. It is the one provider name
  left; it can go once the header alone is known to be enough.
- **D7 The credential check** passes a fresh random UUID as `litellm_session_id` in `litellm_params`. It is never stored.
- **D8 Guards.** (a) The fake provider's strict mode refuses, as OpenCode does, a request without exactly
  `x-opencode-session`; other `x-*` headers are forwarded from the client and must not satisfy it. (b) Wire tests in L1
  assert the header for OpenCode, Fireworks, ChatGPT and Code Assist per dialect. (c) The sweep runs on the built image in
  the release workflow, next to conformance: a LiteLLM update can reach `develop` before it, but not a release.
- **D9 The pi package** sends pi's session id as `session-id` with every request. It is not an `x-*` header, so it ends
  at the gateway. Without it, pi over Chat Completions would share an id between conversations that open the same way.

## Limits we accept

- **What the client itself addresses to the provider wins**, as today. LiteLLM forwards a client's `x-*` headers and does
  not replace one that is there: opencode's own `x-session-affinity` reaches Fireworks, and a client's own
  `x-opencode-session` reaches OpenCode. A top-level `session_id` is LiteLLM's documented override and decides
  OpenCode's header (Fireworks and ChatGPT get the UUID); a line break in it fails that one request with a 400.
  KeyConnect reads these as sources too, so account and session agree unless a client sends several that differ. Only the
  separation per person (D3) does not apply to them. Rejected: removing or replacing
  them. Claude and OpenRouter use such headers, and agent services resume their own sessions by `session_id`.

- **Same first message, no id from the client:** two such conversations of one API key share an id. Nothing in the
  part of the request that stays the same between turns tells them apart safely: agents change the system prompt and
  tools in the middle of a conversation, and hashing them would split it. The id only steers caching and account choice,
  never content. This is left for plain SDK clients, and for pi set up by hand instead of with our package (D9).
- **A constant `prompt_cache_key` for a whole app** makes its conversations one session. Same as today's pins.
- **`previous_response_id` after the pin's hour, with no other id:** the conversation gets a new id and may move account.
  Same as today.
- **LiteLLM's Responses bridge** looks up past turns by the spend log's `session_id`. With stored prompts, conversations
  that share an id (first two points) could be replayed together. KeyConnect ships with
  `store_prompts_in_spend_logs: false`; docs/deploy.md says to leave it off.
- **`KEYCONNECT_PROMPT_CACHE=off`** no longer removes the Gemini session id. The switch is for breakpoints.

## Found on the way (own change, not this one)

With the fields our connect form asks for, these offered providers could not send a single chat request in the sweep,
with or without an id: `gdc` (project missing), `sagemaker` (AWS keys missing), `vertex_ai_beta` (credentials missing), `predibase` (tenant missing), `microsoft_365_copilot` (exchange endpoint
missing), `sagemaker_nova` (AWS keys missing), `vllm` (library not in the image; `hosted_vllm` works), `gradient_ai`
(refuses the router's `max_retries`), `heroku` (address is optional in the form but needed). Partly: `bytez`, `oci`
(streamed Responses and Messages), `custom` (Responses), `v0` (Messages). `fal_ai` is no chat provider.
Done here (task 3.6): a client could add headers to the provider request through `extra_headers` in the body, or
`provider_affinity_header` with `session_id`. On a shared account that let a member pick, for example, the owner's
`openai-organization`.
To check: `previous_response_id` on providers without a Responses API, where LiteLLM's code drops the history without an
error when prompts are not stored.

## Added while building

OpenCode Go was unusable without these, so they are part of this change: the credential check asked an embedding model;
LiteLLM's parameter list for OpenCode lacks `reasoning_effort` and, for some models, `prompt_cache_key`;
`previous_response_id` was recorded and looked up under different ids. Two faults are LiteLLM's own and stay: models
OpenCode serves in Claude's format fail when streamed over Responses or Chat, and one Gemini model there refuses a
thinking summary.

## Review

Cycle 1: same model (15 findings) and cross-model, @propose-review-1 (18). Cycle 2: same model (11); the cross-model
reviewer returned nothing. Cycle 3: same model (8) and cross-model, @propose-review-2 (12). The bound of
three cycles is reached; the fixes for cycle 3 were checked by the author only.

| Finding | Reviewer | Severity | Class | Fate |
|---|---|---|---|---|
| Same first message gives one id, spec said otherwise | both, c1; same, c2 | blocker | actionable | spec scenario corrected, limit documented with the reason |
| Raw client ids reach providers, can name a person, are shared between people | both, c1 | major | actionable | D3: UUID per API key |
| Trailing newline and length rules | same, c1 | minor | actionable | gone with D3 |
| LiteLLM's id first: subagents get the parent, short ids and trace headers lose the session | both, c1 | major | actionable | D1 order reversed |
| `metadata.session_id` overwritten; sources not told apart in the hook | same, c1 and c2 | major | actionable | one source with one exclusion (D1) |
| `metadata.user_id` contradictory between design and spec | both, c1 | major | actionable | D2 |
| Header and ChatGPT body field differ | cross, c1 | major | actionable | D6 |
| Fake accepts any session header | same, c1 | major | actionable | D8 (a) |
| Only OpenCode guarded; conformance does not run on pull requests | both, c1 | major | actionable | D8 (b), (c), claim corrected |
| Fireworks and OpenCode Zen get an id they did not get before | cross, c1 | blocker | contract misread | that is the purpose; affinity only, no stored content |
| `prompt_cache_key` may be one per app | both, c1 | major | trade-off | limit, as today |
| Bridge replays turns by session id | both, c1 | blocker/minor | trade-off | limit; prompts are not stored |
| Pin after one hour | cross, c1 | major | trade-off | limit, as today |
| `KEYCONNECT_PROMPT_CACHE=off` keeps the Gemini id | cross, c1 | major | trade-off | limit |
| Gemini and ChatGPT branches are still provider-specific | cross, c1; same, c2 | minor | trade-off | D5 is a handler; D6 is named as the one exception in the spec |
| Unprefixed `session-id` from any client | cross, c1 | minor | noise | read today, pi needs it, ids are per API key |
| Code Assist test cannot pass after the change | same, c1 | minor | actionable | task 3.1 rewrites it |
| Anthropic SDK client missing in tests; fact list incomplete | cross, c1 | minor | actionable | test-plan 14; Facts |
| Client's top-level `session_id` and forwarded headers beat the UUID | same, c2 | blocker | trade-off | first limit; spec scenarios narrowed; tested (row 11) |
| Lone `x-parent-session-id` decides | same, c2 | major | actionable | excluded, see cycle 3 |
| Sweep gate cannot pass with partial providers | same, c2 | major | actionable | expectation file lists combinations |
| Task 1.1 claimed more than shown | same, c2 | major | actionable | reworded |
| No literal UUID in tests | same, c2 | minor | actionable | test-plan 8 |
| OpenCode at a custom address not guarded | same, c2 | minor | actionable | test-plan 17 (the fake's address cannot match LiteLLM's rule) |
| pi over Chat Completions sends no id | both, c3 | major | actionable | Facts corrected; D9: our pi package sends it |
| Sweep gate allows headers only, Code Assist and ChatGPT differ in the body | both, c3 | major | actionable | spec: header or body field |
| Client's `x-opencode-session` forwarded but not a source | same, c3 | major | actionable | D1 |
| A trace header hides a session LiteLLM saved elsewhere | same, c3 | major | actionable | D1: `litellm_caller_session_id` |
| Lone `x-parent-session-id` gives a subagent the parent's id | cross, c3 | major | actionable | D1: excluded |
| Header and top-level `session_id` that differ: pin and session disagree | cross, c3 | major | actionable | `session_id` comes first; rest is a limit |
| Agent services with their own `session_id` get no id | cross, c3 | minor | trade-off | on purpose: they would start keeping state |
| W3C baggage could name a request | cross, c3 | minor | trade-off | the standard's key is `session.id` |
| Expectation file is a list of provider headers | cross, c3 | minor | noise | test data, not product code |
| Custom address, `prompt`, level of row 18, "restore" wording | both, c3 | minor | actionable | test-plan 4, 9, 18; spec |
