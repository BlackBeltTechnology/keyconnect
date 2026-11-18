# WP-gateway, conformance builder (tasks.md group 4)

Second WP-gateway builder, scoped to protocol conformance. Owns `tests/conformance/**` and
`server/plugin/src/keyconnect_plugin/capabilities.py` only; the main WP-gateway builder (groups 3/7) owns the rest
of `server/plugin/**`, `tests/integration/fake_provider/**` and `tests/integration/test_gateway_*.py`.
Stack: slot 5, built from a clean worktree `/tmp/kc-wt-WP-gateway-conf`.

## Run 1 (slot 5)

### Done (ticked in tasks.md)
4.2, 4.5, 4.8, 4.9, 4.11, 4.13, 4.14, 4.16, 4.27 (9).

### Written, not tickable yet
- 4.6: `test_live_claude.py`, live only (needs `KC_LIVE_CLAUDE_OAT` in the conformance-live environment); not run.
- 4.3: `test_workflow_gates.py` Renovate-bump trigger passes; secrets mapping is a strict xfail (WP-release).
- 4.19: strict xfail (main's iterator hook). 4.23/4.30/4.31: strict xfails (WP-release workflows).
- 4.29: L3, WP-web's e2e (not started).

### Built (all in `tests/conformance/`, see its AGENTS.md)
- `streams.py`: provider streams per dialect for the fake's `sse` replay (Anthropic, Responses, Chat with
  `reasoning_content`).
- `test_signatures.py` (4.9, 4.11), `test_families.py` (4.8, 4.13 + Claude chat fallback, 4.14),
  `test_impersonation.py` (4.5), `test_ignorable_log.py` (4.16 log half; `DebugReplica` clones the slot's LiteLLM
  container with `LITELLM_LOG=DEBUG`), `test_golden_replay.py` + `fixtures/golden/` (pi and OpenAI SDK per family;
  4.16 golden half, 4.2), `record_clients.py` + `fixtures/clients/` + `test_client_replay.py` (Claude Code 2.1.327
  and Codex 0.170.0 recorded against the fake, replayed through the gateway; 4.2).
- `test_output_items.py` (4.19, strict xfail), `test_workflow_gates.py` (4.23/4.30/4.31, strict xfails + 1 pass).
- `test_passthrough.claude(kc, name, model=...)` and `PlainLiteLLM(..., params)` take other upstream models.

### Decisions
- Family runs deploy each family the way `accounts/providers/*.json` does (Kimi native Responses via `openai/*`,
  GLM via `anthropic/*`); DeepSeek is the Chat-bridge case (`reasoning_content` merged onto the answering message).
- Tests that need LiteLLM's model map to know a reasoning/thinking model use real upstream ids
  (`anthropic/claude-sonnet-4-5`, `moonshot/kimi-k2.6`, `deepseek/deepseek-reasoner`): with the account id as the
  upstream model LiteLLM refuses `reasoning_effort`/`thinking` (UnsupportedParamsError, drop_params false).
- 4.5: LiteLLM's ChatGPT provider mints a fresh `session_id` header per request; header values are compared bar it.
- Gemini in the family runs = Google AI Pro via the Code Assist CustomLLM (the fake serves `/v1internal:*`; it
  cannot answer a functionCall, so Gemini's turn-1 tool call in 4.8 is pi-authored).
- Golden fixtures normalise the world tag (`TAG`) and bridge-minted uuids (`UUID`); `KC_GOLDEN_RECORD=1`
  re-records. Client CLIs are not suite dependencies: re-record with `record_clients.py` (docstring).
- 4.2 ticked: fixtures from pi, Codex, Claude Code and the OpenAI SDK replay green; Codex's `client_metadata`
  drop is a separate strict xfail (below).

### For WP-gateway main (needed changes outside my paths; strict xfails mark them)
Items 1 and 3 were fixed by main in 84fff82 (xfails flipped; green on slot 5 rebuilt at f44e761).
1. (done) **Gemini Code Assist refuses `reasoning_effort`** (`test_ignorable_log.py::test_pi_reasoning_request_to_gemini_code_assist`):
   pi with a reasoning Gemini model (any thinking level) through a Google AI Pro account gets 400
   `UnsupportedParamsError: kc_gemini_code_assist does not support parameters: ['reasoning_effort']`.
   `gemini_code_assist.py` should declare/map `reasoning_effort` (-> `thinkingConfig`). High impact for pi users.
2. **Output items never omitted** (4.19, `test_output_items.py`): the streaming iterator hook must end a stream
   with the dialect's error naming an item type that has no form in the client's dialect (Messages: `event: error`,
   no `message_stop`). Today LiteLLM's Messages adapter drops the `image_generation_call` silently. Same for the
   Responses/Chat/non-streamed scenarios of the requirement.
3. (done) **Codex `client_metadata` silently dropped** (`test_client_replay.py::test_codex_client_metadata_is_not_dropped_silently`):
   LiteLLM's openai Responses path removes `client_metadata` (Codex sends it on every turn). Decide: forward it
   (pre-call moves it where LiteLLM passes it, e.g. `extra_body`) or allowlist as ignorable for openai with a debug
   log; either way not silent. If allowlisting, that is a `capabilities.IGNORABLE` row (mine) plus the test change.
4. FYI: `tests/conformance/test_accounts_claude.py` has someone's uncommitted edit (forward_client_headers in
   `PlainLiteLLM`, xfail removed); left untouched.

### For WP-accounts
- **Kimi (and any `openai/*` / `anthropic/*` deployment of a non-OpenAI/Anthropic model) refuses pi's reasoning
  requests**: the deployment model `openai/kimi-k2.6` has no cost-map entry (`moonshot/kimi-k2.6` and
  `moonshotai/kimi-k2.6` do), so LiteLLM raises `UnsupportedParamsError ... lacks supports_reasoning` (400) for
  every request with `reasoning` (pi always sends it for a reasoning model, `effort: none` at thinking off).
  Verified fix: the deployment's `model_info.supports_reasoning: true` (from the catalog's flag);
  `model_info.base_model` does NOT help (LiteLLM's check reads the deployment model's own entry). Same
  check needed for GLM (`anthropic/glm-*` at Z.ai -> `zai/glm-*`) and Copilot. `test_families.kimi_family` uses
  the fixed shape.
  **SERVED (WP-accounts, commit 845e8c7 + L2 `tests/integration/test_accounts_reasoning.py`)**: kimi, zai_glm and
  copilot definitions (v2) carry `deployment.modelInfo: {supports_reasoning: true}`, merged into the deployment's
  `model_info`. In the real wildcard shape (`moonshotai/*` -> `openai/*`, request `moonshotai/kimi-k2.6`) Kimi passed
  Responses/Chat/Messages reasoning even before the flag (the 400 needs the exact-name `kc-model` group). GLM:
  Messages `thinking` passes; Chat `reasoning_effort` / Responses `reasoning` still 400 (`anthropic does not support
  parameters: ['reasoning_effort'], for model=glm-4.6`): a wildcard deployment's model_info registers under
  `anthropic/*`, the check looks up `glm-4.6`. Parent handed the fix to WP-gateway (served model map entries under
  the backend key, e.g. `anthropic/glm-4.6` with supports_reasoning); strict xfail
  `test_glm_chat_and_responses_reasoning_reach_the_provider` flips then.

### For WP-release
- 4.23/4.30: `release.yml` must run the conformance suite (recorded, incl. output-drop tests) and the live suite
  before `images` and `publish` (`needs:`); 4.31: `conformance-live.yml` live job needs a fork guard
  (`if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository`).
  4.3: the live step must get every dedicated account secret the suite reads (`live_secret("...")`), today
  `KC_LIVE_CLAUDE_OAT` (`env: KC_LIVE_CLAUDE_OAT: ${{ secrets.KC_LIVE_CLAUDE_OAT }}`).
  `test_workflow_gates.py` turns green (remove the xfails) once they land.

### Findings
- LiteLLM's Responses bridge emits reasoning items with an extra `role: assistant` field (OpenAI SDK pydantic
  serializer warnings in `test_openai_sdk_golden_replay`); harmless for the SDK.
- `/v1/messages` to an `openai/*` deployment goes upstream as `/v1/responses`.

### State at stop
- Conformance on slot 5 (rebuilt at f44e761): 68 passed, 1 skipped (live), 5 xfailed (4.19 + 4 workflow gates).
  Workflow gates and other no-stack tests: `uv run pytest tests/conformance -q` without KC_STACK_UP.
- Gates: ruff check clean; ruff format --check fails only on other WPs' api files (`db/models.py` ...); mypy clean.
  No server code touched this run (capabilities.py unchanged), so `pytest server` was not re-run.
- Test-order note: a deployment's `model_info.supports_reasoning` is registered into the replica's global model
  map under the bare model name and persists for the replica's life; tests using a real id must not rely on it
  being absent.

### Next, in order
1. When main lands 4.19 (iterator hook): drop its xfail, tick 4.19; add the Responses/Chat/non-streamed scenarios
   of "Output items never omitted" to `test_output_items.py`.
2. When WP-release lands the workflow changes: drop the xfails in `test_workflow_gates.py`, tick 4.3, 4.23, 4.30,
   4.31. 4.6 after a live run (risk register on refusal).
3. Optional depth: more Claude Code/Codex recordings (parallel tool calls, redacted_thinking) via
   `record_clients.py`; Codex/Claude Code bridged to other families.

### From WP-gateway main (run 11): item 2 (4.19 output items) done
- Built (commits ca6dad0..a50f0f6): the plugin's deployment-level hooks (`async_post_call_streaming_deployment_hook`
  per upstream Responses event, `async_post_call_success_deployment_hook` per whole Responses answer) see the item
  before LiteLLM's Responses -> chat bridge drops it; for a Chat/Messages client an item type the bridge cannot
  carry (anything but message, function_call, custom_tool_call, reasoning; chat also tool_search_*) fails the
  request with 502 `keyconnect_unrepresentable_item` naming the type: streamed = at the stream's terminal chunk
  (LiteLLM reads ahead, so content made before it still arrives; no `message_stop` / `finish_reason`),
  non-streamed = error object.
- `test_output_items.py::test_unrepresentable_item_ends_a_messages_stream_with_an_error` now XPASSes (strict ->
  fails) on slot 6: **please drop its xfail and tick 4.19** (WP-gateway did not edit your file). Whole
  `tests/conformance` on slot 6: 72 passed, 1 skipped, only that XPASS failing.
- Extras in `tests/integration/test_gateway_output_items.py` (non-streamed `/v1/messages`, streamed chat over a
  `responses/` deployment). Not covered: a Responses client served by a non-Responses upstream (an Anthropic block
  with no Responses form); no deployment hook sees chat-level chunks there.

## Run 3 (slot 3, combined leftovers builder)
Ticked: 4.29 (parent decision A: results ship with the release).
- Release: the live conformance step in `release.yml` writes `--junitxml=live.xml` (continue-on-error);
  `.github/scripts/conformance_families.py live.xml chat-completions-families.json` lists the families whose
  `test_one_openai_responses_entry_answers_every_family[<f>]` failed (display names) and exits 1 on any other failed
  test; artifact `chat-completions-families` is copied to `ops/api/` before the api image build. Default
  `ops/api/chat-completions-families.json` = `[]`; `ops/api/Dockerfile` copies it to `/etc/keyconnect/`.
  `tests/release/test_release_workflows.py` secret check changed from "secret step is last" to "only the live pytest
  step holds secrets" (the families steps run after it). Commit 38322fe (WP-release paths, parent-approved).
- Server: `routes/web/keys.py` `_chat_families()` reads the file per request (missing/malformed -> []), L1 in
  `test_sync_keys_route.py` (commit bd18efb, WP-sync paths, parent-approved).
- L3 `tests/e2e/conformance-families.spec.ts` (light only): writes the file in the running api container as root
  (`["Kimi"]`, then `[]`), real signed-in API access page shows / hides "Use chat completions for Kimi.".
- Gap left: a listed family's chat completions run is not separately required beyond the rest of the suite
  (no per-family chat test exists; any other failing test blocks the release).
