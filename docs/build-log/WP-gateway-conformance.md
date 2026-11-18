# WP-gateway, conformance builder (tasks.md group 4)

Second WP-gateway builder, scoped to protocol conformance. Owns `tests/conformance/**` and
`server/plugin/src/keyconnect_plugin/capabilities.py` only; the main WP-gateway builder (groups 3/7) owns the rest
of `server/plugin/**`, `tests/integration/fake_provider/**` and `tests/integration/test_gateway_*.py`.
Stack: slot 5, built from a clean worktree `/tmp/kc-wt-WP-gateway-conf`.

## Run 1 (slot 5)

### Done (ticked in tasks.md)
4.2, 4.5, 4.8, 4.9, 4.11, 4.13, 4.14, 4.16 (8).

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
1. **Gemini Code Assist refuses `reasoning_effort`** (`test_ignorable_log.py::test_pi_reasoning_request_to_gemini_code_assist`):
   pi with a reasoning Gemini model (any thinking level) through a Google AI Pro account gets 400
   `UnsupportedParamsError: kc_gemini_code_assist does not support parameters: ['reasoning_effort']`.
   `gemini_code_assist.py` should declare/map `reasoning_effort` (-> `thinkingConfig`). High impact for pi users.
2. **Output items never omitted** (4.19, `test_output_items.py`): the streaming iterator hook must end a stream
   with the dialect's error naming an item type that has no form in the client's dialect (Messages: `event: error`,
   no `message_stop`). Today LiteLLM's Messages adapter drops the `image_generation_call` silently. Same for the
   Responses/Chat/non-streamed scenarios of the requirement.
3. **Codex `client_metadata` silently dropped** (`test_client_replay.py::test_codex_client_metadata_is_not_dropped_silently`):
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

### For WP-release
- 4.23/4.30: `release.yml` must run the conformance suite (recorded, incl. output-drop tests) and the live suite
  before `images` and `publish` (`needs:`); 4.31: `conformance-live.yml` live job needs a fork guard
  (`if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository`).
  `test_workflow_gates.py` turns green (remove the xfails) once they land.

### Findings
- LiteLLM's Responses bridge emits reasoning items with an extra `role: assistant` field (OpenAI SDK pydantic
  serializer warnings in `test_openai_sdk_golden_replay`); harmless for the SDK.
- `/v1/messages` to an `openai/*` deployment goes upstream as `/v1/responses`.

### Next, in order
1. 4.27 (catalog drift per replica), 4.6 (live, `KC_CONFORMANCE_LIVE`), 4.3 (live wiring: WP-release workflow).
2. When main lands the fixes above: drop the strict xfails, tick 4.19 (and 4.23/4.30/4.31 after WP-release).
3. 4.29 is L3 (WP-web's e2e).
