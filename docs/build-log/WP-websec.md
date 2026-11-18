# WP-websec build log

## Run 1 — state at hand-off

Ticked this run (all with passing tests): 5.7, 5.10, 5.11, 5.69, 5.70, 10.5, 10.6, 10.7, 10.8, 10.9, 10.11, 10.12,
10.15, 10.16, 10.17, 10.18, 10.19, 10.20, 10.21, 10.25, 10.26, 10.28, 10.29, 10.32, 10.36, 10.44, 10.45, 10.51,
10.67, 10.69, 10.77, 10.78, 10.79.

Tests: L1 `server/api/tests/unit/websec/` (≈ 95 incl. parametrised; Postgres in Docker, fakeredis, `FakeKeycloak`);
L2 `tests/integration/test_websec_{bff,caddy,gate}.py` (37, real Keycloak through Caddy, slot 4 green at `6013767`).

### Built
- `auth.py`: `resolve()` (store; unknown user -> `identity.service.get().user()` once), `web_principal` (cookie
  `__Host-kc-session`, idle 8 h / absolute 30 d, single-flight refresh, api rate limit, key-create limit on
  `POST /api/web/keys`), `web_csrf` (HMAC of the session id), `app_principal` (RS256 bearer, `azp`=kc-desktop,
  `typ`=Bearer, revoked device refused, then 426 with `min_app_version`/`update_manifest_url`/`download_url`).
- `security/`: `runtime`, `oidc`, `sessions`, `appversion`, `headers`, `gate`, `devices`, `logscrub`, `ratelimit`
  (see its `AGENTS.md`). Token blobs use WP-accounts' `accounts.crypto.KeyRing`.
- Routes: BFF login/callback/logout, gate login/callback, back-channel logout, `/internal/authz`,
  `/api/public/config`, `/api/web/me` (+ admin-only `groups`, WP-web request), `/api/web/devices` list/revoke,
  `/api/app/me`, `/me/notifications`, `/device`, `/signout`.
- `app.py`: history-path fallback (page paths -> index.html; `/api`, `/v1`, `/internal`, `/updates`, `/downloads`,
  `/auth` never), CORS own origin, `SecurityHeaders`, log scrubbing installed.
- `ops/caddy/Caddyfile`: route classes, encoded-slash guard (raw URI), `/internal/*` 404 on all hosts, LiteLLM
  management/UI paths 404 on the main host, admin hosts with forward_auth (fail closed, 10 s), access log without
  query strings or credential headers, `KEYCONNECT_TRUSTED_PROXIES`.
- Realm (WP-sync's file, edited with parent approval — WP-sync please review): browser flow `keyconnect browser`
  with step-up (`acr.loa.map` pwd=1, mfa=2; level 1 password + OTP if configured; level 2 OTP, enrolment if
  missing), client `kc-sessions` (service account, `manage-users` + `view-users`, device revocation only),
  kc-gate back-channel logout URL.
- compose/dev-env (append-only): `KEYCONNECT_SESSION_SECRET`, `KEYCONNECT_ENCRYPTION_KEY` (shared with
  WP-accounts), `KEYCLOAK_SESSIONS_CLIENT_SECRET`, `KEYCONNECT_TRUSTED_PROXIES`; settings `sessions_client_id/secret`
  (+ architecture 4.5 rows). Dependency `pyjwt[crypto]`.

### Decisions
- Page paths are served index.html even without a session; the web client sends signed-out users to
  `/api/web/auth/login` on the `/api/web/me` 401 (E362/“redirect to login” is client-side). Keeps WP-web's e2e
  document handling working.
- JWT `exp` is checked against real time (Keycloak's clock), never the test clock; KeyConnect deadlines (session
  idle/absolute, login txn 10 min, BFF access-token expiry, rate windows) use the test clock.
- Logout: server-side Keycloak logout with the refresh token + `end_session_url` with `client_id` and
  `post_logout_redirect_uri` only (no `id_token_hint`: no token in any URL).
- Back-channel logout errors are 400 `keyconnect_invalid_signature` (OIDC back-channel spec).
- Gate cookie `__Host-kc-gate` SameSite=Lax (LiteLLM SSO round trip); gate accepts `acr` level ≥ 2 (`mfa`, `2`, `3`);
  `acr` 1 at the callback answers 403, auth older than 12 h 401 (Keycloak's `max_age` normally re-asks first).
- Rate windows start at the first request (E3002 timing), Lua over a STRING `kc:api:rate:{bucket}:{subject}:cur`.
- 426 is checked after the bearer (a browser cookie on `/api/app/*` stays 401).
- `test_routes.py` (wave-0 test): stubs behind a credential now answer 401; implemented open WP-websec routes are
  listed in `OPEN`.

### Next (in order)
1. 10.42 / 3.57 log test over all services (L2: grep every container log after sign-in, refresh, desktop sign-in,
   key creation); 10.41 / 10.70 / 5.9 client IP: needs WP-release to drop `--forwarded-allow-ips *` from
   `ops/api/Dockerfile` (keep `--proxy-headers` off; `ratelimit.client_ip` already trusts XFF only from `proxy`).
2. 10.43 / 10.46 L2 with real key creation (3 keys exist), 10.53-10.56 performance, 10.63/10.64 (forward_auth
   down / 60 s delay: Caddy `response_header_timeout 10s` is in place, test it), 10.65 (Postgres + redis-kc down:
   5xx, no data), 10.24 passes in `test_websec_bff.py::test_timeouts_are_kept_on_the_server` (WP-theme's id).
3. 5.5 LiteLLM admin SSO (litellm-admin client generic SSO env on litellm, `disable_password_login_when_sso_enabled`,
   `disable_env_credential_login`, branding), then 5.15/5.60/5.61/5.68/5.71-5.75, 10.22.
4. Audit/alerts: 10.71-10.76, 10.80, 10.81, 10.49, 10.50, 10.73 (audit purge role SQL to WP-release), operator
   alert webhook sender (`operator_alerts`), 10.13/10.14/10.47 (downloads signed URLs — check with WP-release who
   implements `/downloads`), 10.1/10.2/10.3 umbrellas when their tests are done, 10.48 (acr=1 should be sent to the
   second-factor step rather than 403), 10.59/10.60 L3.

### Requests to other WPs
- WP-web: `/api/web/me` is real now (401 without session): e2e mock-only tests need a session fixture (sign in via
  `/api/web/auth/login` -> Keycloak form -> callback, see `tests/integration/test_websec_bff.py::Browser`). `Me.groups`
  is there (admin only). History paths are served by keyconnect-api.
- WP-sync: review the realm edits above; kc-sync untouched (read-only).
- WP-release: `ops/api/Dockerfile` `--forwarded-allow-ips "*"` lets any container spoof `X-Forwarded-For`; drop
  `--proxy-headers`/`--forwarded-allow-ips` (WP-websec's `client_ip` handles Caddy's header).
- WP-theme: browser flow replaced by `keyconnect browser` (same login form; OTP asked for users with OTP; step-up for
  `acr_values=mfa`) — re-run theme OTP tests.

### Known failures / notes
- Other WPs' in-flight changes (catalog service registration) broke the api image built from the main checkout;
  slot 4 was built from a clean worktree (`git worktree add --detach /tmp/kc-ws4 <commit>`), removed at hand-off.
