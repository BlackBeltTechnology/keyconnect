# LiteLLM extension points (verified)

Checked against the installed source of the official image `ghcr.io/berriai/litellm:main-stable`,
LiteLLM **v1.109.1** (image built 2026-11-12). Paths are relative to the `litellm` package.
Re-check on every LiteLLM bump; the conformance suite covers the behaviour.

## How KeyConnect builds on it
- **Image:** `FROM ghcr.io/berriai/litellm@<digest>` + `pip install keyconnect-plugin` + `config.yaml`.
  No source patch, no `litellm-enterprise`.
- **Hooks:** `integrations/custom_logger.py` `CustomLogger`: `async_pre_call_hook` (:417),
  `async_post_call_failure_hook` (:474), `async_post_call_success_hook` (:495),
  `async_post_call_streaming_iterator_hook` (:526), `async_log_success_event` (:190), and the deployment-level
  `async_post_call_success_deployment_hook` (:297), `async_post_call_failure_deployment_hook` (:307),
  `async_post_call_streaming_deployment_hook` (:355) (raw upstream answers and events: unrepresentable items,
  provider failures), `async_pre_call_deployment_hook` (:280) (after the strategy chose the deployment, before
  the call; called from `utils.py` `async_pre_call_deployment_hook` for `acompletion`, `aresponses`,
  `anthropic_messages`: Claude Code compat, then Anthropic prompt caching), `async_post_call_response_headers_hook` (:446) (extra
  client response headers, called by the proxy before the first streamed chunk: Anthropic's
  `anthropic-ratelimit-unified-*` usage headers) and `log_post_api_call` (:145) (raw provider answer or stream parser). Loaded via
  `litellm_settings.callbacks: <module>.<instance>` (`proxy/proxy_server.py` `get_instance_fn`).
- **Routing strategy:** `types/router.py:1151` `CustomRoutingStrategyBase`
  (`async_get_available_deployment`, `get_available_deployment`); installed with
  `Router.set_custom_routing_strategy`. The proxy config has no key for it, so the plugin installs
  it at startup.
- **Sticky routing:** `router_utils/pre_call_checks/deployment_affinity_check.py`, unified
  deployment affinity: user-key, Responses `previous_response_id` and session-id affinity with TTL;
  cache key hashes the user key so clients can't steer each other's pins.
- **Accounts as deployments:** `proxy/management_endpoints/model_management_endpoints.py`
  `/model/new` (:3021), `/model/update` (:3248), `/model/delete` (:2841), stored in the DB with
  `STORE_MODEL_IN_DB=True`.
- **Claude subscription tokens:** `llms/anthropic/common_utils.py` `is_anthropic_oauth_key` (:483)
  and `optionally_handle_anthropic_oauth` (:520) accept `sk-ant-oat…` tokens and add the OAuth beta
  header. So a Claude Pro/Max account is a normal `anthropic/*` deployment whose key
  `keyconnect-api` keeps fresh.
- **Model map:** `__init__.py:411` `model_cost_map_url` = env `LITELLM_MODEL_COST_MAP_URL`,
  **default GitHub `main`**. Reload: `POST /reload/model_cost_map` (admin), schedule:
  `/schedule/model_cost_map_reload`. KeyConnect points the URL at `keyconnect-api`, which serves
  the image's bundled map overlaid with models.dev; this replaces per-worker `register_model`
  (`utils.py:4221`) and stops silent model-data pulls from GitHub.
- **Provider headers:** raw provider headers come back as `llm_provider-*`
  (`litellm_core_utils/core_helpers.py:666`), used for quota windows.
- **Responses bridge keeps Claude signatures:** `responses/litellm_completion_transformation/`
  `reasoning_items.py` (`encode_thinking_blocks` / `decode_thinking_blocks`) and
  `transformation.py` (~:1735) carry signed `thinking_blocks` in `encrypted_content` and restore
  their order. Basis of design D2.
- **UI plugin (KeyConnect workspace):** `proxy/plugin_routes.py` `register_plugins_from_config` reads
  `general_settings.plugins` (`os.environ/` resolved like any config value); KeyConnect registers one plugin
  `keyconnect` with `url: os.environ/KC_PLUGIN_URL` (`https://gateway.<domain>/kc-plugin`) and no `plugin_key`
  (`/plugin-proxy` unused). The UI frames the URL and posts `{type: "litellm-auth", session_claim}`; the claim comes
  from `GET /api/plugins/auth-token`, a 30 s Fernet token keyed `HMAC-SHA256(LITELLM_SALT_KEY, plugin)`
  (`_plugin_fernet`, :141). `LITELLM_SALT_KEY` also encrypts stored credentials (`common_utils/encrypt_decrypt_utils.py`
  `get_salt_key`: falls back to the master key), so it never changes. keyconnect-api holds only the derived key
  (`KC_PLUGIN_AUTH_KEY`). The workspace choice is `localStorage["litellm_plugin_mode"]` (UI chunk `0s3qnzd8b57y0.js`,
  default `ai-gateway`; built-in entries `ai-gateway`, `chat`, `moyai`); `ROOT_REDIRECT_URL` sends `/` to KeyConnect's
  start page. Conformance: `tests/conformance/test_plugin_registration.py`, `test_litellm_write_routes.py`. Design D7,
  D8, D14 of change group-admins-and-admin-plugin; spike `spikes/s1-litellm-ui-plugin.md`.

## Not used, and why
- `llms/claude_code/harness/`: runs the `claude` CLI per turn. That is client impersonation; it is
  against D2.
- `llms/chatgpt/authenticator.py`: reads and refreshes a local auth file
  (`CHATGPT_TOKEN_DIR`). Its own refresh would race with KeyConnect's single-flight refresh, so
  ChatGPT tokens come from `keyconnect-api`.
- `custom_auth` / `enterprise_custom_auth` (`proxy/auth/user_api_key_auth.py:192`): virtual keys
  are kept instead, so spend logs, budgets and the LiteLLM admin site work.
- Organizations, team admins, audit logs, JWT auth, SSO beyond 5 users: licence-gated (see
  `litellm.md` §1.4).
