# tests/integration

L2: pytest against the compose dev stack (`ops/compose.yaml`) with fake providers. Run: `uv run pytest tests/integration`.

| File | Purpose |
|---|---|
| `conftest.py` | Re-exports `kcfixtures`. |
| `fake_provider/app.py` | Fake upstream (OpenAI chat, Responses, Anthropic messages; streaming). `POST /_control` per-model rule {status, delay_ms, headers, body, sse, times}; `GET /_requests` log; `POST /_reset`. |
| `kcfixtures.py` | Session `stack` (starts compose unless `KC_STACK_UP=1`), `master_key`, `fake` (Fake), `clock` (Clock.advance → redis-kc `kc:test:clock_offset_ms`), `litellm_admin` per replica, `fake_deployment`, `kc` (KcWorld: members in redis-kc, keys with `kc_user`, accounts on the fake provider; upstream model = account id). |
| `test_gateway_routing.py` | WP-gateway core path in real LiteLLM: group isolation, 404, reservation lifecycle, 429 cooldown + retry, empty output 502, one request event. |
| `test_gateway_models.py` | WP-gateway: `/v1/models` through Caddy (%2F id), main-host `/v1` allowlist 404s unseen upstream (E159), 15 s key cache bound (E161), bust revokes 20 keys at once (P109, one api replica), p95 ≤ 100 ms at 50 callers (P111, `KC_PERF_WINDOW_S`). |
| `kcstack.py` | Constants from env (`KC_BASE_URL`, `KEYCONNECT_HTTP_PORT`, `KC_PORT_*`): `ROOT`, `COMPOSE`, `PROXY`, `LITELLM`, `FAKE`, `FAKE_INTERNAL`, `REDIS_KC_PORT`, `KEYCLOAK_ADMIN`; `wait_until()`. |
| `test_stack_smoke.py` | L2 exemplar: Caddy health, fake answer through Caddy (own account via `kc`), status/delay control, replica B serves the deployment, test clock. |
| `test_sync_realm.py` | WP-sync, 5.1/5.16: realm import (session values, admin composite, clients, kc-sync read-only), password grant refused per client, user clients have default scopes and a kc-desktop PKCE access token carries `sub`. Bootstrap admin of `master` via `KEYCLOAK_ADMIN`. |
| `test_web_stack.py` | WP-web, 11.4/11.6: static web assets public and data-free (E402), `/api/web/me` 401 without session (skips while 501), old `/api` 301 to `/api-access` (E405). |
| `test_websec_bff.py` | WP-websec: real Keycloak sign-in through Caddy (`Browser` with manual `__Host-` cookies), cookies, callback without login cookie, CSRF, refresh, logout, Keycloak back-channel logout, forged logout token, desktop bearer + 426, headers, history paths, idle timeout. |
| `test_websec_caddy.py` | WP-websec: Caddy route classes (raw request targets): `/internal/*` 404 on every host, encoded slashes, `/auth/admin*`, LiteLLM management paths on the main host, admin hosts redirect to the gate sign-in, query-free logs. |
| `test_websec_gate.py` | WP-websec: admin gate with the real realm: unenrolled admin enrols TOTP (computed from `totpSecret`), gate session, `kcadmin.` admitted; member refused. |
| `test_sync_events.py` | WP-sync (`admin_client` re-fetches the admin token on 401): SPI -> api -> redis-kc mirror within 10 s (move, second group, disable, admin role), tampered event 4xx, replay harmless, backstop `full_sync()` via `compose exec`. |
| `test_sync_keys.py` | WP-sync: key routes run in the api container with a store-derived `Principal` (no web session yet): sk-kc- secret + prefix list (5.42), revoke twice = 1 delete/1 audit, 401 on both replicas (5.47), foreign revoke 404 (5.46), one team key no LiteLLM user (5.41), rename keeps one team (5.19), out-of-order events end in C with key in team C (5.96), group delete while api down applied by backstop (5.97), group loss -> 401 + create 403 (5.29 key half), LiteLLM stopped -> 503, stays Active (5.100). |
| `test_sync_admin.py` | WP-sync: admin grant/removal creates/deletes the LiteLLM `proxy_admin` user (5.74), admin unblock of a suspended key reverted by reconcile (5.92), restore actor 1:59 vs 2:01 + audit append-only (5.93), unparseable rules / Keycloak stopped keep last valid rules + alerts (5.85). Clears `keyconnect-admin` holders first (5-seat cap). |
| `desktop_kit.py` | WP-desktop helpers: `Driver` (the app's Rust flows via `client/src-tauri/examples/l2_driver.rs`, JSON lines), `CaptureProxy` (plays the app's server, records requests, `down()`/`up()`, `short_tokens`, `stubs` for routes not landed yet), `Keycloak` (users, desktop offline sessions), `browser_login`, `sign_in`. |
| `test_desktop_signin.py` | WP-desktop: redirect URIs (10.30), PKCE + offline_access (12.9), cancel then late redirect (12.56), app sign-out keeps the web session (12.62, uses WP-websec's `Browser`), unusable config (12.66), replayed refresh token (12.67), sign out while offline (12.75). |
| `test_desktop_loopback.py` | WP-desktop: provider login loopback listener of the signed-in app: sockets, LAN, path/state, one post (12.30); port busy per family (12.49). `/api/app/logins*` stubbed until WP-accounts lands. |
| `fake_oauth.py` | WP-accounts fake provider OAuth (token/refresh/device/Copilot exchange/userinfo by path shape). L1 in-process over ASGI; L2 `python fake_oauth.py <certdir>` serves TLS with a test CA (`bundle.pem` = certifi + CA, reused across restarts). Control: `/_control/reset|approve|script|device|tokens|calls`. |
| `accounts_compose.yaml` | WP-accounts L2 overlay (not in the shared files): `fake-oauth` service on an ephemeral port, keyconnect-api trusts it via `SSL_CERT_FILE`. |
| `test_accounts_logins.py` | WP-accounts L2: logins via Caddy with a kc-desktop bearer; definitions pointed at the fake by a higher-version DB row. PKCE (6.8), reopen/TTL (6.9), duplicate (6.12), no tokens in bodies (6.15), device (6.35, 6.52), stalled exchange (6.43), parallel redirect (6.44). |

