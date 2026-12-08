# security (WP-websec)

Web security of keyconnect-api (design D14, spec `web-security`). Callers use `auth.py` dependencies, not
these modules, except the routes owned by WP-websec.

| File | Purpose |
|---|---|
| `__init__.py` | Package marker. |
| `runtime.py` | `Runtime(settings, redis, oidc, db_factory)` process handles, `get()` / `set_runtime()` (tests); `now()` honours the L2 test clock. |
| `oidc.py` | Keycloak OIDC through Authlib: `_Client` (Authlib `OAuth2Client`, its two HTTP hooks sent via our httpx client), `OIDC.authorization` (state, nonce, PKCE S256, public issuer), `redeem` (code exchange + ID token: `CodeIDToken` iss/aud/azp/exp/iat/nonce/at_hash), `refresh`, `client_credentials`, `logout`, `end_session_url`, `verify` (joserfc RS256, iss, real-time exp, `azp`). JWKS cache; unknown `kid` refetch at most once per 30 s. Errors `TokenInvalid`, `GrantRejected`, `KeycloakUnavailable`. |
| `sessions.py` | `web_sessions` rows: cookie names, `create`, `load` (revoked/idle 8 h/absolute 30 d), `touch`, `revoke`, `revoke_keycloak` (back-channel), HMAC `id_hash` and `csrf_token`, sealed tokens (`accounts.crypto.KeyRing`), `fresh_tokens` single-flight refresh (`kc:api:sesslock`, 10 s, one re-read, `RefreshBusy` -> 503, `SessionEnded` -> 401). |
| `appversion.py` | `X-KeyConnect-App` semver check: `below(version, minimum)` (missing/malformed = below, pre-release < release). |
| `headers.py` | `SecurityHeaders` ASGI middleware: CSP, HSTS (`preload` opt-in), nosniff, no-referrer, `X-KeyConnect-API`. |
| `gate.py` | Admin hosts: `admin_host`, `admin_origin` (= `Settings.origin_for`, public URL scheme/port; modular-server-deployment), `GATE_ACR` (`mfa`), `MAX_AUTH_AGE_S` (12 h), `blocked_path` (LiteLLM non-SSO logins on the gateway host, spike 2.11).; `blocked_path` matches the decoded (until stable), slash-collapsed, lower-case path. |
| `logscrub.py` | Log-record factory: access log without query strings; bearer, JWT, `sk-` keys and `name=value` secrets redacted in every logger.; also `gh[pousr]_`, `AIza`, `ya29.`, Copilot `tid=` tokens. |
| `devices.py` | Device revoke: `delete_offline_session` (kc-sessions service account, admin API `sessions/{sid}?isOffline=true`), `revoke` (mark revoked, `Channel.SESSIONS`). |
| `ratelimit.py` | `hit(rt, bucket, subject)`: windows from the first request (Lua, KeyConnect clock) for `signin` (IP/min), `api` (user/min), `keys` (user/hour), `key`/`keyip`/`keyfail` (API-key routes, per min), `logins` (all sign-in starts per 10 min: bounds login records); `count`/`check` without a Runtime; 429 + `Retry-After`; `client_ip` reads `X-Forwarded-For` only when the peer is in `KEYCONNECT_EDGE_PEERS` (hostnames re-resolved 60 s, CIDRs) or `KEYCONNECT_TRUSTED_PROXIES`; client = right-most chain address in neither (replaced or appended chains); `reset_trust()` for tests. See change: modular-server-deployment.; `ClientIP` middleware applies it to the ASGI client (access log). |
| `requestguard.py` | `RequestGuard` ASGI middleware: body caps (1 MB, `POST /v1/messages/count_tokens` 32 MB; declared length or streamed, 413 envelope), `/v1/*` API key checked (`keyauth`) before the body is read; body replayed to the app. |
| `alerts.py` | Operator alerts: evaluates `catalog_stale` (> 6 h), `refresh_failure_rate` (> 20% of connected accounts), `gate_login_errors` (`login_error`: >= 10 kc-gate `LOGIN_ERROR` in a sliding 5 min, redis zset); the only sender of `operator_alerts` rows (one open + one resolved POST, 3 retries with backoff, then dropped); service `alerts` (redis lock, `KEYCONNECT_ALERT_INTERVAL_S`). |
