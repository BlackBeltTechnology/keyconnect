# WP-websec build log

## Authlib sign-in run (slot 6; parent decisions: Authlib option 1, then option a)
Ticked: 10.83, 10.84 (E3020 L2), 10.85 (E3021 L1). Commits `57dc0a1` (spec), `e35b138`, `b99d2db`, `bc38f5e`.
- `security/oidc.py`: protocol and token checks are Authlib 1.9 (`authlib>=1.9,<1.10`, `joserfc>=1.8,<2`; PyJWT
  dropped from keyconnect-api): `_Client` subclasses Authlib's framework-agnostic `OAuth2Client` and overrides only
  `_fetch_token`/`_refresh_token` to send through our one `httpx.AsyncClient` (Authlib's own httpx integration
  imports `httpx2` when present: only in the dev venv via litellm, so tests and the image would run different
  HTTP stacks; `authlib.jose` is deprecated in 1.9, Authlib itself uses joserfc + `CodeIDToken`). Starlette
  integration rejected: it keeps sign-in state in a client-side signed session cookie (our cookie rules forbid it).
  State/nonce/PKCE (S256) generation, authorize URL, code/refresh/client-credentials requests (client_secret_post),
  token-response and OAuth-error parsing, `CodeIDToken` (iss, aud contains client, azp, real-time exp, iat not in the
  future, nonce, at_hash, auth_time when max_age) and joserfc RS256-only JWS are Authlib's. Ours: JWKS cache +
  refetch throttle, login records, cookies, gate, back-channel logout. Unit test
  `test_authlib_hooks_overridden_by_oidc_client_still_exist` fails if an Authlib upgrade renames the hooks.
- `routes/web_auth.py`: record `kc:api:logintxn:{binding}.{state}` + pending set `kc:api:loginbind:{binding}` (new
  key spec); `__Host-kc-login` holds only the binding (must look like one we issued) and is cleared by the callback
  that ends the browser's last pending sign-in (L2 `test_sign_in_sets_only_the_session_cookie` asserted this and was
  red since `998c7bb`).
- Security review (security-hardening skill, STRIDE over the callback): spoofing/login CSRF: a foreign browser's
  cookie never reaches another browser's record (E3020 L2/L1); tampering: PKCE S256 + nonce + at_hash bind code,
  ID token and access token; new checks that the old code missed and now fail closed: `azp` mismatch with a
  multi-audience token, `iat` in the future, `at_hash` mismatch (seen failing on the old code); `alg` none/HS256,
  unknown kid, wrong iss/aud/nonce, expiry still refused (E3021, 11 cases, one generic 401, record consumed);
  information disclosure: tokens still only in the sealed blob, no token in URLs/cookies (L1/L2 asserts); DoS:
  one extra short-lived set per binding, still bounded by the `logins` cap; no new secrets or endpoints.
- Results: `uv run pytest server` 997 passed, 1 failed (`test_release_realm.py::test_password_policy_and_brute_force_detection`
  expects `length(12)`; pre-existing since `998c7bb` set the realm minimum to 8, not touched). ruff, ruff format,
  mypy clean. L2 on slot 6 (`tests/integration/test_websec_*.py test_theme_*.py`, websec overlay): 82 passed,
  1 skipped, 7 failed: `test_websec_downloads::test_installer_url_lives_five_minutes` and
  `test_websec_perf::test_role_removal_reaches_kpi_scope_within_10s` fail only after `test_websec_outage` (pass alone),
  the 5 `test_websec_alerts` fail even alone with the overlay env present (webhook receives nothing; not looked into,
  no change of mine touches alerts). L3 `web.spec.ts websec.spec.ts` 95 passed / 7 skipped, `theme.spec.ts` 36 passed.
- Staging: `ops/staging.sh up keycloak keyconnect-api`, sign-in with a throwaway user (deleted) lands on /metrics,
  `/api/web/me` 200, only `__Host-kc-session` (Strict) left.
### Re-run
- `eval "$(ops/test-stack.sh env 6)"; docker compose -f ops/compose.yaml -f ops/compose.test.yaml -f tests/integration/websec_compose.yaml --profile replicas up -d --wait --build`
- alerts alone: `docker compose ... up -d --wait --force-recreate keyconnect-api` (a test recreates api without the
  overlay), then `uv run pytest tests/integration/test_websec_alerts.py`; downloads/perf: run them before `test_websec_outage.py`.

## Logout `jti` run (slot 6; one builder acting as WP-gateway, WP-sync, WP-websec)
- Security review 14.2 L3 finished (`c12484c`): `backchannel_logout` requires a non-empty `jti` and accepts it
  once (`keys.api_logout_jti(jti=...)` = `kc:api:logoutjti:{jti}`, `SET NX EX 300`, outlives the 2-minute `iat`
  window); a replay is 400 and ends nothing. L1 `test_websec_bff.py` (missing `jti` in the bad list, new replay
  test, seen failing first); L2 `test_websec_bff.py` 23 passed with `test_websec_caddy_hardening.py` (Keycloak's
  real logout tokens carry `jti`).
- 14.2 Resolution rows updated (`37f0b86`): L1 plugin half (`f8a8ac6`), L3 jti, M4 count_tokens follow-up (`bfc63b2`).
- `test_websec_caddy_hardening.py` accepts 503 next to 502 (`9126c8e`): WP-gateway 3.95 made inference upstreams
  health-checked, so Caddy answers 503 itself when none is ready.
- Next for WP-websec: unchanged (10.3 after WP-gateway's SSRF tests; L10 owner role with WP-release).

## Security review 14.2 fix run (slot 4; one builder acting as WP-websec, WP-accounts, WP-sync, WP-release)
Ticked: 14.2 (all 7 mediums fixed, each with a test written first and seen failing). Per-finding resolution with
commits: `openspec/changes/archive/2026-11-20-build-keyconnect-gateway/reviews/security-review-14.2.md` "Resolution".
Commits: `3785164` (M7), `fbb6448` (M6), `56a10e1` (M1 M2 M3 M5), `439766b` (M4), `e6b1605` (L1-L5, L9),
compose.test limits, docs. Full `uv run pytest server` 957 passed. L2 on slot 4 (clean worktree, accounts overlay):
websec caddy/hardening/bff/logs/gate/keys/events/clientip/downloads/litellm_sso, web_session, sync_realm,
gateway_models, accounts logins/refresh/identity/quota, gateway_fetch_caps green; `test_revoked_keys_401_at_once_after_the_bust`
needs `KC_EXTRA_PROFILE=api-replica` (api-b), not run.
### WP-websec part
- `security/requestguard.py` (`RequestGuard`, innermost middleware): body caps 1 MB / count_tokens 32 MB (declared or
  streamed -> 413 `keyconnect_request_too_large`), `/v1/*` API key checked before the body; body replayed to the app.
- `errors.handle` is public (middleware renders the envelope); `Code.TOO_LARGE`.
- `ratelimit.count/check` (no Runtime), buckets `key`, `keyip`, `keyfail`, `logins`; `limit_for(settings, bucket)`.
- `web_auth`: restart path hits `signin`; every `start_login` hits `logins` (all IPs, 10,000 / 10 min); back-channel
  logout token needs `iat` within 120 s. `gate.blocked_path` decodes. `oidc` JWKS refetch <= 1 per 30 s. Caddyfile:
  `log default` filter + more deleted headers, `(max_body)` snippet.
- keyauth.py (WP-gateway's file, M5 only, parent-approved): limits, negative cache, principal memoised in
  `request.scope["state"]` (RequestGuard + dependency count once). WP-gateway test `test_gateway_count_tokens.py`
  `reservations()` now ignores `kc:api:rate:*` counters.
### Next / deferred
- L3 `jti` store needs a key in `ledger/keys.py` (WP-gateway). L1 plugin-side logscrub patterns (WP-gateway).
- L10 audit-table owner role (with WP-release; doubt-driven review first).

## Run 6 — state at hand-off
Ticked this run: 5.60, 5.61, 10.1, 10.2, 10.72 (5). Commits `621a00f`, `ccae7b9`, `d99e257`, `be5839e`.
Green on slot 4 (clean worktree `/tmp/kc-wt-WP-websec` at `388a0ea`+): L2 `tests/integration/test_websec_*.py`
70 passed / 6 skipped (69 + new X323), L3 `websec.spec.ts` 11 passed / 4 skipped (gateway tests run in light only).
No server code changed this run (tests only), so the full `uv run pytest server` was not re-run.
### Fixes (tests only)
- F105: going to `/ui/` first races the LiteLLM UI's own client-side redirect to `/ui/login` (aborts any goto);
  the gate sign-in now starts at `/sso/key/generate` (gate -> Keycloak -> LiteLLM SSO -> `/ui/?login=success`).
  LiteLLM's header is not a `nav`: the logo is `img[src*="get_image"]:visible`. Dark mode is next-themes with a
  `dark` class from LiteLLM's own toggle (localStorage `theme`, default light), not `prefers-color-scheme` alone:
  the test sets both (decision: spec input "prefers-color-scheme" cannot drive an unchanged LiteLLM). Favicon: the
  page has the static Next icon first and `/get_favicon` last (the last wins) -> check `.last()`. The web client has
  no icon link at all: "unchanged" = no `get_favicon` link / `get_image` img.
- Suite order: `test_websec_outage` restarts Postgres; Keycloak's pool then 500s the next master token -> the
  outage test now waits for a working master password grant. `test_websec_attribution` clears all `gateway.%`
  gate rows (the window query takes any gateway row; L3 gate sign-ins minutes earlier joined the window).
- 10.72 (X323) in `test_websec_audit.py`: user creation sends no SPI event, so Ben is made known by `full_sync()`
  first; the group add then yields exactly one `membership.change` row, actor = bootstrap admin's master user id
  (Keycloak `authDetails.userId`, WP-sync `61910e5`), source keycloak, group None -> data.
### Observed, not ours
- After a redis-kc restart keyconnect-api logs `redis ConnectionError ... Connection lost` once per pooled
  connection (mirror write, notify publish, kpi lock); recovers on reconnect. An event hitting it is dropped to the
  5-minute sync (WP-sync `_apply` logs it).
- Slot images: `keyconnect/api:s4` was untagged and `litellm:s4` rebuilt by something outside this run mid-run;
  a rebuild from the worktree fixed it. Check `docker images | grep :s4` if `--no-build` compose ups fail.
### Next
1. 10.3: tick only after WP-gateway's SSRF tests 10.38, 10.39, 10.52, 10.82 are ticked (log-scrub half done).
2. Nothing else open for WP-websec (10.62 is WP-theme's manual check).

## Run 5 — state at hand-off (Docker paused by the user mid-run: host disk full, L1 only)
Ticked this run: none. 10.57 was ticked by WP-desktop (`674b1b5`, their loop); nothing left for it.
L1 green: api unit websec/security/authz/web_auth (128) + `tests/unit/websec` + plugin logscrub (132).
### Written, not yet run (commit `44cbe5a`)
- `tests/e2e/websec.spec.ts` describe "gateway host" (light project only; seats are stack-wide): F104 (5.60) and
  F105 (5.61). Setup `tests/integration/websec_seats.py N` (clear admins, drop `default_user_id`, N admins granted in
  order with a full sync each; prints the last as JSON), called with `execFileSync("uv", ...)` from the repo root.
  Gate sign-in in the browser: `http://gateway.<host>/ui/` -> Keycloak form -> CONFIGURE_TOTP (selectors assumed
  from Keycloak's default `login-config-totp.ftl`: `input[name=totpSecret]`, `#totp`, `#userLabel`, `#saveTOTPBtn`;
  the theme does not override it — verify on first run).
- 5.61: the pinned LiteLLM UI renders BOTH logos in the nav: `<img src="/get_image" class="dark:hidden">` and
  `<img src="/get_image?theme=dark" class="hidden dark:block">`; the test emulates the colour scheme, takes the
  visible `nav img`, fetches its src and compares bytes with `ops/brand/logo-{light,dark}.png`. If LiteLLM's `dark:`
  variant is class-based (not `prefers-color-scheme`), the dark half needs LiteLLM's own theme toggle instead —
  check on first run. Favicon: `link[rel~=icon]` href bytes = `ops/brand/favicon.ico`.
- Run: `eval "$(ops/test-stack.sh env 4)"; KC_BASE_URL=http://localhost:$KEYCONNECT_HTTP_PORT npx --prefix tests/e2e
  playwright test -c tests/e2e websec.spec.ts -g "gateway host" --project light`. The first attempt failed only
  because the disk filled (Keycloak token 500, postgres on a read-only FS); `websec_seats.py 6` itself worked (40 s).
### Next (in order)
1. When Docker is allowed again: rebuild slot 4 from a clean worktree of HEAD, run the two L3 tests above, fix, tick
   5.60 and 5.61.
2. Re-run the websec L2 suite (`tests/integration/test_websec_*.py`) + `websec.spec.ts` on slot 4; if green tick the
   umbrellas 10.1 (BFF/devices: all child tests ticked, 10.57 done) and 10.2 (Caddy/rate limits: all ticked).
3. 10.3: log-scrub half done (10.48 etc.); the SSRF half's tests 10.38, 10.39, 10.52, 10.82 belong to WP-gateway
   (architecture section 2) and are still open — tick 10.3 only after those.
4. 10.72 still blocked on WP-sync: `identity/sync.py` still records `actor="keycloak"` (lines ~100, ~177); needs the
   admin actor from the admin event's `authDetails.userId`.
- 10.62 is WP-theme's (manual), not ours.

## Run 4 — state at hand-off
Ticked this run: 10.13, 10.14, 10.47, 10.54, 10.55, 10.56, 10.33, 10.34, 10.61, 10.59, 10.60, 10.66 (12).
Full `uv run pytest server` 858 passed. L2 + L3 green on slot 4 (clean worktree `/tmp/kc-wt-WP-websec` at `8e33421`).
Tests added: L1 `test_websec_app.py` +1 (revoke committed before publish), `test_websec_bff.py` +2 (pool starvation,
X317 restart); L2 `test_websec_{downloads,events,replicas}.py` (6); L3 `tests/e2e/websec.spec.ts` (3 x 3 projects).
### Built (run 4)
- `security/devices.revoke` commits before publishing on `Channel.SESSIONS` (the stream's re-check read an uncommitted
  `revoked_at` and fell back to the 5-min recheck); callers no longer commit.
- `auth.web_principal` commits (frees its DB connection) before `fresh_tokens`: >15 parallel requests per replica at
  expiry starved the pool (waiters held connections, the lock holder needed one) -> 30 s timeouts.
- `routes/web_auth.callback`: `LoginExpired` (no/foreign/expired login txn) on a browser navigation
  (`Sec-Fetch-Mode: navigate`) restarts sign-in with `prompt=login` (Keycloak asks the password again; a browser that
  keeps blocking the cookie cannot loop through the SSO session). Non-navigation stays 401 (E363 unchanged).
- `tests/integration/websec_replicas.yaml`: `api-c` (profile `api-replica`); run 10.56 with
  `docker compose -f ops/compose.yaml -f ops/compose.test.yaml -f tests/integration/websec_replicas.yaml --profile replicas --profile api-replica up -d --wait --build`.
  Refreshes counted by Keycloak (REFRESH_TOKEN events stored only during the test, config restored).
### Decisions (run 4)
- Parent approved `tests/e2e/websec.spec.ts` (WP-web's dir) and ticking 10.33/10.34/10.61 on WP-desktop's
  `client/src-tauri/tests/rules.rs` (`issuer_must_be_same_origin_under_auth`, `open_in_app_link`; checked).
  10.57 (10 calls x 100 iterations) left to WP-desktop (parent asked them for the loop); tick it when it lands.
- F310 "rename": no web rename exists (spec: the app's Settings label applies at its next sign-in), so the test
  re-registers ThinkPad's session via `PUT /api/app/device` with "Work laptop".
- L3 needs `KC_BASE_URL=http://localhost:$KEYCONNECT_HTTP_PORT` (playwright default is 8480).
### Next (in order)
1. 5.60 / 5.61 L3 (gateway host): plan — a Python setup script (clear admins, drop LiteLLM `default_user_id`,
   6 admins granted in order, `full_sync()`; reuse `test_sync_admin._clear_admins`, `test_websec_gate.make_user`)
   called from the spec via `execFileSync("uv", ["run", "python", ...])`; run only in the `light` project (seats
   are global). Browser: `http://gateway.localhost:<port>/ui/` -> gate -> Keycloak form -> CONFIGURE_TOTP (read
   `input[name=totpSecret]`, RFC 6238 SHA-1 over the raw secret, see `test_websec_gate.totp`) -> 403 text "LiteLLM
   admin seats are full" for admin 6; then `/metrics` (silent SSO) scope selector has "All groups". 5.61: seated
   admin, LiteLLM UI logo src light/dark (`/get_image`, `?theme=dark`) and favicon `/get_favicon`; check how the
   pinned LiteLLM UI picks dark first.
2. 10.72 still blocked on WP-sync (admin actor from `authDetails.userId`; sync still records `actor="keycloak"`).
3. 10.57 after WP-desktop's loop; then umbrellas 10.1 / 10.2 / 10.3 (log-scrub half) once the remaining ids are done.
### Notes (run 4)
- WP-release is adding `uri path_regexp /{2,} /` and `..` handling to `(guards)` in `ops/caddy/Caddyfile`: re-read
  the Caddyfile before any edit and keep their lines.
- `ruff format --check server/api` flags other WPs' files (e.g. `db/models.py`); not touched.

## Run 3 — state at hand-off
Ticked this run (tests pass, L2 green on slot 4 built from a clean worktree of HEAD): 10.50, 5.5, 5.15, 5.75, 5.71,
5.72, 10.48, 3.57 (8). Full `uv run pytest server` 843 passed.
Tests added: L2 `test_websec_attribution.py` (1), `test_websec_litellm_sso.py` (7), `test_websec_logs.py` (1),
`test_websec_gate.py` +1 (E3006); L1 `test_websec_gate.py` (step-up + seat-refusal log), plugin `test_logscrub.py` (4).
### Built (run 3)
- LiteLLM admin site SSO (`ops/compose.yaml` litellm env, append-only): `PROXY_BASE_URL` = `http://gateway.<domain>:<port>`,
  `GENERIC_*` for client `litellm-admin` (authorize URL browser-facing, token/userinfo on `keycloak:8080`),
  `GENERIC_USER_ID_ATTRIBUTE=sub` (seats use the Keycloak subject). Silent after the gate sign-in (Keycloak session).
  Production TLS: WP-release must switch these `http://...:port` values with its scheme work.
- Branding: `ops/brand/{logo-light.png,logo-dark.png,favicon.ico}` mounted at `/brand` (`UI_LOGO_PATH*`,
  `LITELLM_FAVICON_URL`). PLACEHOLDERS (solid PNGs, desktop icon); replace with the real artwork, same names.
- `/internal/authz` logs seat refusals (`admin <id> refused on <host>: LiteLLM admin seats are full`).
- Gate callback: `acr` < 2 -> one step-up round back to Keycloak (`acr_values=mfa`, txn field `step`), a second
  miss -> 403 (no loop).
- `keyconnect_plugin/logscrub.py` (parent-approved, WP-gateway's package): log record factory redacts provider
  error text (`<Name>Exception - ...`, `Error code: NNN - ...` up to the next blank line) in messages and `exc_text`.
  A record factory instead of per-logger/handler filters: covers every logger and later handlers, never drops.
- `ops/litellm/config.yaml` (parent-approved): `general_settings.disable_auto_add_proxy_admin_to_teams: true`.
### Decisions (run 3)
- `disable_env_credential_login` NOT set (parent suggested it): it refuses the master-key `/login` inside LiteLLM,
  which breaks the spec's break-glass scenario (X129, SSH tunnel + master key). The gate blocks it publicly.
- E1013 "delete delayed 30 s": LiteLLM (both replicas) paused while admin 2 loses the role; admin 6 refused during
  the pause, admitted after unpause + sync. E3006 L2: the reachable real-stack acr=1 case is a level-1 web session;
  Keycloak asks the second factor without a password form. acr 3 / WebAuthn are L1 (acr strings).
- 3.57 phase B uses the master key: the KcWorld key gets blocked by the api's reconcile while the throwaway starts.
### Findings / requests (run 3)
- WP-sync: on the pinned LiteLLM a master-key UI `/login` (break-glass) CREATES `default_user_id` (proxy_admin),
  which then holds one of the 5 seats (and LiteLLM's SSO cap). `sync_seats` should delete `default_user_id`
  (spike 2.11 saw no row on 1.109.1). My tests drop it themselves.
- WP-gateway: review `logscrub.py` + the 2 lines in `hooks.py`, and the config.yaml line. NOTE: commit `fabe621`
  swept WP-gateway's then-uncommitted `hooks.py` edits (capabilities) into HEAD; `c22638a` restored HEAD's
  hooks.py to the committed base + my 2 lines only (index-only commit; your working-tree edits untouched).
- WP-release: dev downloads dir is empty and `KEYCONNECT_DOWNLOAD_URL_SECRET` blank, so 10.13/10.14/10.47 cannot run
  L2; need fixture installers + update files (+ `.sig`) for the dev version and a dev secret.
- Shared image tags (`keyconnect/litellm:dev`, `keyconnect/api:dev`) are overwritten by other builders' builds: verify
  the container content after `up --build` (one run picked up a foreign image). Tests that `up` from the main checkout
  recreate services with bind mounts (path differs from the worktree) — harmless, volumes persist.
- Slot 4 Postgres was at WP-kpi's uncommitted `0003`; reset with `down -v` this run.
- One unexplained 4-failure run of `test_websec_litellm_sso.py` (passed 3x after); watch for flakiness.
### Next (in order)
1. 10.72 still blocked on WP-sync (admin actor from `authDetails.userId`).
2. 10.13 / 10.14 / 10.47 once WP-release provides dev installers + secret (behaviour is in `routes/releases.py`:
   origin from settings, HMAC over `version/file:expires`, test-clock expiry).
3. 10.54 / 10.55 (`/api/app/events` re-check within 5 min; exists now in `routes/app/events.py`), 10.56 (needs 3
   api replicas in a test overlay), 10.59 / 10.60 / 5.60 / 5.61 L3, then umbrellas 10.1 / 10.2 / 10.3.


## Run 2 — state at hand-off

Ticked this run (all with passing tests, L2 green on slot 4 at `e8d7e1f`): 10.49, 10.74, 10.75, 10.76, 10.80, 10.81,
10.10, 10.22, 10.27, 10.63, 10.64, 10.65, 5.68, 10.35, 10.42, 10.43, 10.46, 10.41, 10.70, 5.9, 10.71, 10.73, 5.73,
10.53 (24).

Tests added: L1 `test_websec_alerts.py` (14), `test_websec_clientip.py` (5); L2 `tests/integration/test_websec_`
`{alerts,stack,outage,keys,clientip,audit,masterkey,perf}.py` (21). The alert tests need the overlay
`tests/integration/websec_compose.yaml` (webhook capture `websec-hook`, alerts every 2 s); start slot 4 with
`docker compose -f ops/compose.yaml -f ops/compose.test.yaml -f tests/integration/websec_compose.yaml --profile replicas up -d --wait --build`
(after `eval "$(ops/test-stack.sh env 4)"`, from a clean worktree of HEAD + `ops/.env`).

### Built (run 2)
- `security/alerts.py`: the only `operator_alerts` sender (service `alerts`, redis lock, `KEYCONNECT_ALERT_INTERVAL_S`
  default 60): evaluates `catalog_stale` (> 6 h since the last accepted models.dev download; never accepted = WP-gateway's
  first-run alert), `refresh_failure_rate` (> 20% of non-disconnected accounts in `refresh_failing`),
  `gate_login_errors` (`login_error()`: >= 10 kc-gate `LOGIN_ERROR` within a sliding 5 min, redis zset by event time;
  resolved when the last 5 min of KeyConnect time hold < 10). Posts JSON `{incident,status,title,detail,opened_at,
  resolved_at}`; 1 + 3 retries (1, 2, 4 s), then that state counts as sent. Incidents of other WPs are sent as-is.
- `security/ratelimit.ClientIP` middleware (outermost): `X-Forwarded-For` (last hop) only from the `proxy` container;
  rewrites the ASGI client so uvicorn's access log and the limits use it. Caddy sends `X-Forwarded-For {client_ip}`
  to keyconnect-api (`(to_api)` snippet), so `KEYCONNECT_TRUSTED_PROXIES` decides the client IP.
- Caddy access log also drops `Location` (Keycloak's redirect carried the authorization code) and `Referer`.
- Audit retention: backup job `purge` (runs at container start and nightly): creates `keyconnect_audit_purge`
  (NOLOGIN), revokes UPDATE/DELETE/TRUNCATE on `audit_events` from `keyconnect`, deletes rows > 1 year as the purge role.

### Edits in other WPs' files (parent-approved, own commits — owners please review)
- WP-sync `routes/keycloak_events.py`: `login_error` -> `alerts.login_error(client_id, time_ms)` (commit `abab766`).
- WP-release `ops/backup/backup.sh`: failure opens / success resolves `backup_failure` row; `purge` step (above).
- WP-release `ops/api/Dockerfile`: uvicorn `--no-proxy-headers` (was `--proxy-headers --forwarded-allow-ips "*"`).
- `services.py` (shared hook): `register("alerts", ...)`; settings `alert_interval_s` + architecture 4.5 row.

### Decisions (run 2)
- No migration for the audit role: WP-kpi had an uncommitted `0003` in flight; the REVOKE lives in the backup job's
  idempotent `purge`. Optionally move it into a WP-websec migration later (`REVOKE ... FROM CURRENT_USER`).
- Burst windows use Keycloak event times (`time_ms`); 10 events spanning 4:59 alert, 5:01 do not.
- 10.22: checked on the deployment compose file (only `proxy` publishes, container ports ⊆ {80, 443}); the dev file
  publishes `127.0.0.1:$KEYCONNECT_HTTP_PORT:80` only. Production 443 is WP-release's TLS work.
- 10.73 ticked on WP-sync's `test_sync_admin::test_restore_attributes_the_admin_within_two_minutes` (same scenario).
- Unknown `Host` on the dev Caddy answers an empty 200 (Caddy default); harmless but noted (tests must send a known Host).

### Next (in order)
1. 10.50 (several candidate admins -> unknown admin): parent relayed the `attribute()` fix to WP-sync; once it lands,
   add an L2 case (Ben t-1:00 + Ana t+0:30 -> unknown; Ben t-1:59 + Ana t-2:01 -> Ben) reusing `test_sync_admin`
   helpers (`_edit_then_log`, `RECONCILE`, `AUDIT`) and tick.
2. 10.72 needs WP-sync: audit actor = the Keycloak admin (SPI must forward the admin event's `authDetails.userId`;
   sync records `actor="keycloak"` today). Request filed in this log.
3. 5.5 LiteLLM admin SSO (litellm-admin client generic SSO env on litellm, admin seats, branding), then 5.15, 5.60,
   5.61, 5.71, 5.72, 5.74, 5.75, 10.22-adjacent 5.x.
4. 10.48 (acr=1 -> send to the second-factor step instead of 403), 10.54/10.55 (event-stream re-check: device revoke /
   moves within 5 min; WP-sharing's `/api/app/events`), 10.56 (single-flight refresh across api replicas — only one
   keyconnect-api replica in the test stack today), 10.13/10.14/10.47 (downloads, with WP-release), 10.59/10.60 L3,
   10.1/10.2 umbrellas.
5. 3.57 (gateway-runtime log scan with a marker prompt and fake-provider 400 echo): reuse `test_websec_keys` log grep.

### Requests to other WPs (run 2)
- WP-sync: `attribute()` "exactly one admin" (relayed by parent); 10.72 admin actor; review the keycloak_events line.
- WP-release: review backup.sh (alerts + purge) and the Dockerfile CMD; consider `CREATE ROLE keyconnect_audit_purge`
  in `init-databases.sh` too.
- Other L2 suites that sign in many times: the per-IP sign-in limit is 10/min; clear `kc:api:rate:signin:*`
  (`test_websec_bff.reset_signin_limit`) as WP-web does.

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
