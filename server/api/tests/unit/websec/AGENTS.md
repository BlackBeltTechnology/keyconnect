# server/api/tests/unit/websec

WP-websec L1 tests. Postgres in Docker (skips without), fakeredis, a fake Keycloak (`FakeKeycloak`).

| File | Purpose |
|---|---|
| `conftest.py` | Postgres per test (schema at head), `redis` (fakeredis), `keycloak` (RSA-signed tokens, JWKS, code exchange with PKCE, rotating refresh with reuse detection, logout, delays), `rt` (installed `Runtime`), `clock` (test clock offset), `client` (ASGI httpx), `ws` helpers (`add_user`, `sign_in`, `cookie_of`, `web`). |
| `test_websec_bff.py` | Sign-in, cookies, no token in the browser, `/api/web/me`, callback replay/state/expiry/PKCE, CSRF, idle and absolute timeouts, single-flight refresh (parallel, dead holder, slow holder), logout, back-channel logout (fresh `iat`, `jti` once: replay refused). |
| `test_websec_app.py` | Semver order, desktop bearer (`azp`, expiry, issuer, typ, signature), 426 matrix, store-only group/role, `/api/app/me`, notifications, device registration. |
| `test_websec_icons.py` | Web client brand icons and manifest (`server/web/public`) are served without sign-in with image/manifest types. |
| `test_websec_public.py` | `/api/public/config`, hardening headers, HSTS preload option, CORS own-origin only, page-path fallback to `index.html`. |
| `test_websec_gate.py` | Gate sign-in (role, `acr`, 12 h), host-scoped 8 h gate session, `/internal/authz` (redirect, admit, re-check role and seat, blocked LiteLLM logins, access log). Admin-host write policy: `REFUSED_WRITES` (encoded, case, slash, dot-segment, unknown verbs), `ALLOWED` (reads, reads-as-POST, admin pause, LiteLLM-owned, Moyai left alone), Keycloak host unaffected, fail closed without method/URI; refusal audited as `gate.refused`. See change: group-admins-and-admin-plugin. |
| `test_websec_membership.py` | Authorization from the membership records: token group/role claims ignored, desktop first sight creates the user (no group -> "You need an invite"), suspended refused on web/desktop/gate, role removal applies on the next request. See change: keyconnect-owns-membership. |
| `test_websec_join_signup.py` | `/api/web/auth/login?create=1` sends `prompt=create` (join page sign-up); none without it. See change: group-admins-and-admin-plugin. |
| `test_websec_logs.py` | Log scrubbing patterns and the installed record factory. |
| `test_websec_streamcheck.py` | `/api/public/stream-check`: comments only for the whole period, SSE + no-buffer headers, 7th per minute 429. See change: fix-desktop-reconnecting. |
| `test_websec_ratelimit.py` | Sign-in per IP (window from first attempt), API per user (shared IP), desktop calls, key creation limit read from settings. |
| `test_websec_alerts.py` | Operator alerts: stale catalog (5 h 59 m / 6 h 1 m, test clock, once + resolved), refresh-failure rate (20% / 30%, disconnected excluded), kc-gate `LOGIN_ERROR` burst window, webhook retries (4 POSTs), one-replica lock, no webhook. |
| `test_websec_clientip.py` | `ClientIP` middleware: `X-Forwarded-For` only from edge peers / trusted proxies, right-most untrusted address (Traefik-appended chain, spoofed left entries), default trusts nobody, no special hostname, edge hostname resolved once per 60 s. See change: modular-server-deployment. |
