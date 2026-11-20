# Security review 14.2: pre-release hardening (OAuth, secrets, untrusted input, admin hosts)

Scope: `server/api/src/keyconnect_api` (accounts, security, identity, routes), `server/plugin/src/keyconnect_plugin`,
`ops/caddy/Caddyfile`, `ops/compose*.yaml`, `ops/keycloak/realm`, `ops/*.sh`, `.github/workflows`, `client/src-tauri`
(and the desktop/web UI templating it renders). The intended model is design D6/D14/D15/D17 and specs web-security,
identity and litellm-admin. Accepted risks come from `reviews/cycle-{1,2,3}-decisions.md` and `build-deviations.md`.
Method: I traced each code path end to end (file:line below) and checked the claims with local probes. The probes were
the Caddyfile in a throwaway `caddy:2-alpine` container (`caddy adapt` route order, path-matcher probes, log
redaction), FastAPI `TestClient`, the `logscrub`/`gate` functions and the pinned LiteLLM 1.109.1 sources in `.venv`.
The unit suites `server/api/tests/unit/{websec,accounts,test_gateway_outbound.py}` and `server/plugin/tests` passed
(528 tests). `npm audit --omit=dev` (server/web, client) found 0 issues, and `pip-audit` on the exported API runtime
lock found no known vulnerabilities. I did not start a Docker stack.

**Counts:** critical 0 · high 0 · medium 7 · low 11

## Resolution

| Finding | Resolution | Test |
|---|---|---|
| M1 Caddy logs | fixed in `56a10e1`: access and error (`log default`) loggers redact the query and delete `Authorization`, `Proxy-Authorization`, `Cookie`, `X-Api-Key`, `X-Goog-Api-Key`, `Api-Key`, `X-Litellm-Api-Key`, `Ocp-Apim-Subscription-Key`, `X-Keyconnect-Signature`, `X-Csrf-Token`, `Referer` | L2 `tests/integration/test_websec_caddy_hardening.py` (throwaway Caddy, 502 -> `http.log.error`, greps `docker logs`) |
| M2 body size | fixed in `56a10e1`: Caddy `request_body max_size` 32 MB inference + count_tokens, 1 MB everything else to keyconnect-api (declared length -> 413 before dialling); keyconnect-api `RequestGuard` (1 MB / 32 MB, chunked too) authenticates `/v1/*` before reading the body; `max_length` on the free-text body fields | L2 `test_websec_caddy_hardening.py`, `test_websec_caddy.py` (chunked, 401 before body); L1 `test_websec_v1_hardening.py` |
| M3 login records | fixed in `56a10e1`: restart path counts toward `signin` per IP; every sign-in start counts toward a deployment-wide `logins` cap (10,000 per 10 min, <= ~8 MB of records). redis-kc gets no `maxmemory` (with `noeviction` it would refuse ledger writes); the count cap is the guard | L1 `websec/test_websec_bff.py` (restart limited, records bounded) |
| M4 provider SSRF | fixed in `439766b`: `ProviderClient` uses `outbound.fetch` for every call (hosts = the definition's own URL hosts, https, public IP pinned with SNI, no redirects, 5 MB); `identity.url`, `quota.usageUrl`, `models.url` must be https; Copilot exchange `api_base` must be https on `deployment.apiBaseHosts` (`.githubcopilot.com`, copilot v3) before it is written. L2 overlays list `fake-oauth` in `KEYCONNECT_TEST_OUTBOUND_PRIVATE_HOSTS` (honoured only with the test clock). Follow-up (not in this finding): count_tokens forwarded to the credential's `api_base` with plain httpx; fixed in `bfc63b2` (WP-gateway): through `outbound.fetch` (https, the `api_base` host, public pinned address, no redirects, 1 MB) | L1 `accounts/test_accounts_ssrf.py`; L2 accounts suite + `test_gateway_fetch_caps.py` through the guard; follow-up L1 `test_gateway_count_tokens.py` (http, private, metadata address, redirect refused) |
| M5 `/v1` key routes | fixed in `56a10e1`: `keyip` per IP (every call), `key` per key hash (count_tokens included, counted once: the principal is memoised on the request), `keyfail` per IP checked before a LiteLLM lookup, unknown keys negative-cached 15 s (bounded at 10,000 per replica) | L1 `test_websec_v1_hardening.py` |
| M6 password policy | fixed in `fbb6448`: `length(12) and notUsername and notEmail and passwordHistory(3)`, brute force on with `failureFactor` 10, temporary lockout (60 s steps, 15 min max). Existing realms are not re-imported: operators set it once in the admin console | L1 `test_release_realm.py`; L2 `test_sync_realm.py` (imported realm refuses weak passwords) |
| M7 action pins | fixed in `3785164`: every `uses:` pinned to a commit SHA with the tag in a comment; Rust toolchain `1.100.0` | `tests/release/test_release_workflows.py::test_every_third_party_action_is_pinned_to_a_commit_sha` |
| L1 unscrubbed LiteLLM text | fixed in `e6b1605` (api): `LiteLLMError` text scrubbed before it is stored or logged; logscrub adds `gh[pousr]_`, `AIza`, `ya29.`, `tid=`. Plugin half fixed in `f8a8ac6` (WP-gateway): the plugin's logscrub inside LiteLLM redacts the same patterns | L1 `websec/test_websec_logs.py`, `test_websec_v1_hardening.py`, plugin `test_logscrub.py` |
| L2 gate path encoding | fixed in `e6b1605`: path decoded until stable, `//` collapsed, lower-cased before matching | L1 `websec/test_websec_gate.py` |
| L3 logout token replay | fixed in `e6b1605` (freshness): `iat` required within 2 minutes. `jti` replay check fixed in `c12484c`: `jti` required, accepted once (`kc:api:logoutjti:{jti}`, key added in `6953a3b`, `SET NX EX 300`, outlives the 2-minute window); a replay is 400 and ends nothing | L1 `websec/test_websec_bff.py` (`test_backchannel_logout_validates_the_token`, `test_backchannel_logout_token_replay_is_refused`) |
| L4 JWKS refetch | fixed in `e6b1605`: unknown `kid` or empty set refetches at most once per 30 s | L1 `test_websec_v1_hardening.py` |
| L5 pasted-key duplicates | fixed in `e6b1605`: same audit + 5/hour limit as the OAuth path (409, then 429) | L1 `accounts/test_accounts_logins.py` |
| L6 rate limits fail open | accepted (parent decision; design.md Risks) | - |
| L7 redis auth, flat network | deferred: ACL users for both redis instances and split networks touch every service's connection settings (LiteLLM, the plugin in `server/plugin`, api, backup) and need a full L2 re-run; not cheap or safe inside this fix run (WP-release next) | - |
| L8 upgrade TOCTOU | deferred: verifying and running by digest needs digest resolution in `upgrade.sh`, `image@digest` compose overrides and a signed-registry L2 fixture (WP-release next) | - |
| L9 empty updater key | fixed in `e6b1605`: the desktop build step fails when `TAURI_UPDATER_PUBKEY` is empty. Deferred: the embedded-key assert in the desktop startup smoke (`client/`, WP-desktop) | `tests/release/test_release_workflows.py::test_desktop_build_refuses_an_empty_updater_pubkey` |
| L10 audit table owner | deferred: a dedicated migration-owner role, ownership transfer and separate `migrate` credentials are an irreversible DB-role change (doubt-driven review first; WP-release + WP-websec) | - |
| L11 admin KPIs without 2FA, master realm public | accepted (parent decision; design.md Risks) | - |

---

## Medium

### M1. Caddy logs still write credentials: the error log has no filter, and API keys in alternative headers are kept
- **Location:** `ops/caddy/Caddyfile:16-33` (`(access_log)` filter: deletes only `Authorization`, `Cookie`, `X-Api-Key`,
  `X-Csrf-Token`, `Set-Cookie`, `Location`, `Referer`; `request>uri` query redaction applies to the access logger only).
  LiteLLM 1.109.1 also authenticates the key headers `x-goog-api-key`, `API-Key`, `Ocp-Apim-Subscription-Key` and
  `x-litellm-api-key` (`litellm/types/proxy/auth/special_headers.py:7-12`).
- **Verified by probe:** I sent `POST /v1/messages?key=…` with `x-goog-api-key`, `API-Key` and `x-litellm-api-key`
  set. All three header values appeared in clear in Caddy's stdout. The access line had `uri: /v1/messages?[redacted]`,
  but the `http.log.error` line, which Caddy writes on every upstream failure (502/504, LiteLLM or keyconnect-api down
  or restarting), had the full `uri: /v1/messages?key=sk-kc-…` and all request headers.
- **Exploit scenario:** a Gemini- or Azure-style SDK sends the KeyConnect key in `x-goog-api-key`/`API-Key`, and every
  request writes a usable `sk-kc-` key to the proxy log. During an upstream outage, the error log also records
  `/api/web/auth/callback?code=…&state=…`, Keycloak `/auth/…?code=…`, and the signed `/downloads/…?sig=` and provider
  query secrets. Anyone with log access (log shipping, support bundles) can replay them. This breaks A27/E47 ("no API
  keys … in any log", "access logs redact query strings").
- **Fix:** add `delete` filters for `x-goog-api-key`, `api-key`, `ocp-apim-subscription-key`, `x-litellm-api-key`,
  `proxy-authorization` and `x-keyconnect-signature`. Configure the default/error logger with the same `format filter`
  (a global `log default { format filter { … } }` block covering `request>uri` and the header list), or exclude
  `http.log.error` from stdout. Alternatively, refuse the alternative key headers at Caddy on the main host
  (`request_header -x-goog-api-key` …) if no supported harness uses them.
- **Test exists:** no. `tests/integration/test_websec_logs.py`/`test_websec_caddy.py` cover `Authorization` and the
  access-log query only.

### M2. Unauthenticated request bodies have no size limit and are parsed before authentication
- **Location:** Caddy has no `request_body { max_size }` (`ops/caddy/Caddyfile:57-108`). Uvicorn runs with no limit
  (`ops/api/Dockerfile:25`). FastAPI reads and JSON-parses the body before it resolves the `ApiKeyUser`/`WebUser`
  dependency, e.g. `routes/count_tokens.py:96`. Free-text fields have no length caps either (`ApiKeyAccount.api_key`,
  `LoginRedirect.redirect_url`, `routes/app/accounts.py:94-102`).
- **Verified by probe (TestClient):** invalid JSON with no key gives **422** (the body was parsed first). A 20 MB JSON
  body with no key was read, parsed and only then answered **401**.
- **Exploit scenario:** an anonymous client streams large JSON bodies to `/v1/messages/count_tokens` (or any
  `/api/web/*`/`/api/app/*` POST) on the main host. Each request makes keyconnect-api allocate and parse the full
  body: memory and CPU exhaustion of the API that also serves the BFF, the admin gate (`/internal/authz` → admin hosts
  fail closed) and the catalog. The same applies to the three LiteLLM inference paths.
- **Fix:** set `request_body { max_size … }` in Caddy per route class, e.g. ~1 MB for `/api/*` and `/v1/models*`,
  ~8 MB for `/v1/messages/count_tokens`, and an explicit cap (e.g. 32 MB) for the LiteLLM inference POSTs. Add
  `max_length` to the free-text body fields. Optionally add an ASGI `Content-Length` guard in keyconnect-api.
- **Test exists:** no.

### M3. Anonymous requests to `/api/web/auth/callback` write unlimited login transactions into redis-kc
- **Location:** `routes/web_auth.py:143-157`. When there is no or a bad `__Host-kc-login` and `Sec-Fetch-Mode:
  navigate` is set, the callback calls `start_login(...)`, which `HSET`s a 10-minute hash (`web_auth.py:71-82`). The
  callback, unlike `/api/web/auth/login` (`web_auth.py:137`), has no `ratelimit.hit`. redis-kc runs
  `--maxmemory-policy noeviction` with no `maxmemory` (`ops/compose.yaml:159-162`).
- **Exploit scenario:** an attacker loops `GET /api/web/auth/callback?state=x` with `Sec-Fetch-Mode: navigate` (one
  header, no cookie). Each request stores a ~400-byte hash for 10 minutes: ~1,000 req/s holds ~240 MB. Spread over
  IPs, this grows redis-kc, which holds the quota ledger, pins, membership mirror and rate limits, until host OOM. Ledger
  writes then fail, and routing degrades to "own accounts only" or 503 for everyone.
- **Fix:** add `await ratelimit.hit(rt, "signin", client_ip)` before the restart in `callback` (as in `login` and
  `gate_login`). Give redis-kc a `maxmemory` with an alert, and consider moving login transactions to a separate
  logical DB or redis instance.
- **Test exists:** partly. `test_websec_bff.py:95` (X317) tests the restart, not its rate.

### M4. Provider OAuth, refresh, device-code, usage, model-list and identity calls skip the outbound SSRF guard
- **Location:** `accounts/oauth.py:161-176` (`ProviderClient` uses a plain `httpx.AsyncClient`) and
  `accounts/service.py:59`. Only catalog and insight use `outbound.fetch` (`outbound.py:57-109`). The schema does not
  force https on `Identity.url` (`accounts/definitions.py:75`), `Quota.usage_url` (`:100`) or `Models.url` (`:109`).
  The Copilot `api_base` comes from the exchange answer (`oauth.py:275-277`) and is written unchecked into the LiteLLM
  deployment (`refresh.py:103-104`, `logins.py:402/505`).
- **Exploit scenario:** D14/A28/E28 promise that *provider* fetches go only to allowlisted hosts over HTTPS, connect to
  the validated public IP, follow no redirects and have a size cap. Today a provider-definition mistake (an
  `http://`/internal URL in a usage or model list, which the schema accepts), or a DNS answer for a provider host that
  points at an internal address, makes keyconnect-api send the account's bearer token to that address. There is no IP
  pinning, so DNS rebinding works. A compromised or malicious exchange response can also redirect all of a Copilot
  account's traffic (prompts and token) to any `api_base`.
- **Fix:** route `ProviderClient._send_h` through `outbound.fetch` with a per-definition policy (hosts = the hosts of
  every URL in the definition, `max_bytes=MAX_BYTES`). Add `pattern=r"^https://"` to the three URL fields. Validate the
  Copilot `api_base` against an allowlist (`*.githubcopilot.com`, https) before writing it.
- **Test exists:** no. `test_gateway_outbound.py` tests `outbound.fetch` itself, and the accounts tests use the fake
  OAuth app over plain httpx.

### M5. API-key routes in keyconnect-api have no rate limit and no negative cache
- **Location:** `keyauth.py:89-139`. Each unknown key calls LiteLLM `/key/info` and caches nothing (`:94-97`), and no
  `ratelimit.hit` runs on `/v1/models*` or `/v1/messages/count_tokens`. `routes/count_tokens.py:96-112` forwards to the
  provider with the chosen account's token (own, gift or group spare) at no quota cost.
- **Exploit scenario:** (a) Anonymous: random `Bearer` values on `GET /v1/models` turn each request into one LiteLLM DB
  lookup, amplifying load onto LiteLLM and its Postgres. (b) A group member hammers `count_tokens`, which costs no
  quota, with a large body. KeyConnect has no throttle on this, so another member's subscription token makes unlimited
  provider calls until Anthropic rate-limits or flags the *owner's* account. D14 says "rate limits on the KeyConnect
  API and key endpoints", and the `api` bucket exists but is applied only to web/app principals (`auth.py:86,127`).
- **Fix:** apply `ratelimit.hit(rt, "api", user_id)` in `api_key_principal` after it resolves the user, and add a
  per-IP bucket for failed key lookups. Cache negative `/key/info` results briefly (e.g. 15 s keyed by hash). Consider
  a separate, tighter `count_tokens` bucket per user per account.
- **Test exists:** no.

### M6. Keycloak realm sets no password policy
- **Location:** `ops/keycloak/realm/keyconnect-realm.json`. There is no `passwordPolicy` key (verified by parsing:
  `passwordPolicy = None`). `bruteForceProtected: true` (line 11) uses Keycloak defaults (failureFactor 30, temporary
  lockout only).
- **Exploit scenario:** D14 delegates the password policy to Keycloak, but the realm has none, so a member can choose
  `a`. Member accounts have no second factor and hold API-key creation and subscription account control, so guessing
  a weak password at a 30-try lockout cadence gets full control of the account (create `sk-kc-` keys, disconnect or
  share accounts). Admin hosts are protected by the OTP step-up; the main web client (and its "All groups" KPIs for
  admins, L11) is not.
- **Fix:** set `passwordPolicy` (e.g. `length(12) and notUsername and notEmail and passwordHistory(3)`, plus
  `passwordBlacklist` if available). Consider `failureFactor` 10 and `permanentLockout` false with a longer wait.
  Assert both in `test_release_realm.py`.
- **Test exists:** no (`server/api/tests/unit/test_release_realm.py` does not check the policy).

### M7. Release jobs that hold signing secrets use mutable action references
- **Location:** `.github/workflows/release.yml`. The `desktop` job (`environment: release`, with
  `TAURI_SIGNING_PRIVATE_KEY`, Apple and Windows certificates, lines 151-200) uses `dtolnay/rust-toolchain@stable` (a
  moving **branch**, line 171). All other actions are pinned only to major tags (`actions/checkout@v4`,
  `docker/*@v3/@v6`, `sigstore/cosign-installer@v3`, `gitleaks/gitleaks-action@v2`), including the `images` job with
  `packages: write` + `id-token: write`.
- **Exploit scenario:** whoever controls one of those action repos (account takeover, malicious push to `stable`)
  runs code in the release job. That code exfiltrates the updater signing key, notarization credentials or the
  Windows certificate, or signs and pushes a backdoored image with the release's own keyless cosign identity, which
  `ops/upgrade.sh` then trusts. This is exactly the A06/supply-chain path the release design guards against.
- **Fix:** pin every `uses:` to a full commit SHA (keep the tag as a comment) and let Renovate bump them. Replace
  `dtolnay/rust-toolchain@stable` with a SHA plus `toolchain: <version>`.
- **Test exists:** no (consider a CI lint that fails on non-SHA `uses:` in `release.yml`).

---

## Low

### L1. Unscrubbed LiteLLM response text is stored in the DB, and logscrub misses several provider token formats
- **Location:** `litellm_admin/client.py:50` (`LiteLLMError(r.status_code, r.text[:500])`), stored raw in
  `litellm_write_log.error` (`client.py:73`) and logged in `accounts/refresh.py:109`, `routes/web/keys.py:125/154` and
  `litellm_admin/seats.py:56`. `security/logscrub.py:13-25` patterns: probed, `ghu_…` (GitHub/Copilot), `AIza…`
  (Google keys) and Copilot `tid=…;exp=…` tokens pass through unless they appear as `api_key=`/`token=`.
- **Scenario:** a LiteLLM validation or DB error that echoes the request (FastAPI 422 `input`, Prisma errors) on
  `/model/new` or `/model/update` puts a provider token in plaintext in the KeyConnect DB and its backups. The
  logscrub layer covers the log line only when the value is `sk-…` or in key=value form.
- **Fix:** run `logscrub.scrub` on the message before building `LiteLLMError`, and store only status plus a scrubbed
  excerpt. Add patterns for `gh[pousr]_[A-Za-z0-9]{20,}`, `AIza[0-9A-Za-z_-]{30,}`, `ya29\.[\w.-]+` and `tid=[^\s;]+`.
- **Test exists:** partly (`test_websec_logs.py` covers bearer, JWT, `sk-` and key=value).

### L2. The gate's LiteLLM login-path block can be bypassed with percent-encoding (needs an admin gate session)
- **Location:** `security/gate.py:18-20,46-48` matches the raw `X-Forwarded-Uri` (`routes/internal_authz.py:36-40`).
  Probed: `/%6cogin` and `/%73so/debug/login` are **not** blocked, while LiteLLM (Starlette) decodes them to `/login`
  and `/sso/debug/login`.
- **Scenario:** an admin who already has a gate session reaches LiteLLM's password or master-key login. The design
  says these are blocked at the gate (D14, spike 2.11). This bypasses the "SSO only" rule, but not authentication.
- **Fix:** `urllib.parse.unquote` (repeat until stable), lowercase and collapse the path before matching, or match
  the login routes in Caddy (whose path matcher decodes) in the `admin_host` snippet.
- **Test exists:** literal paths only (`server/api/tests/unit/websec/test_websec_gate.py`).

### L3. Back-channel logout tokens are not checked for freshness or replay
- **Location:** `routes/web_auth.py:280` (`verify(..., check_exp=False)`). No `iat` window and no `jti` store.
- **Scenario:** a captured logout token (sent in clear on the compose network; the endpoint is also public on the
  main host) can be replayed at any time to end that user's or session's KeyConnect sessions. The impact is forced
  sign-out (DoS) only.
- **Fix:** require `iat` within ~2 minutes (or `exp` when present) and remember `jti` in redis-kc for that window.
- **Test exists:** no (`test_websec_bff.py` covers signature, aud and events).

### L4. Every unknown `kid` refetches the JWKS
- **Location:** `security/oidc.py:156-166`. An unknown `kid` forces `_jwk_set(force=True)` on every call.
- **Scenario:** unauthenticated JWTs with random `kid`s sent to `/api/keycloak/backchannel-logout` or as `Bearer` on
  `/api/app/*` each trigger one Keycloak `/certs` request, amplifying load onto Keycloak.
- **Fix:** rate-limit forced refetches (e.g. at most one per 30 s) and answer `TokenInvalid` in between.
- **Test exists:** no.

### L5. Pasted API-key duplicates get a distinct answer that is not audited or rate-limited
- **Location:** `accounts/logins.py:586-593` answers `409 DUPLICATE` directly. The OAuth path goes through
  `_duplicate` (audit + 5/h, `logins.py:327-351`).
- **Scenario:** a member can test whether a given provider key is already connected anywhere in the deployment.
  This needs the key itself, so the impact is small. It still breaks D6 ("generic message, rate-limited and audited").
- **Fix:** reuse `_duplicate` for the key path.
- **Test exists:** no for the audit and rate-limit part.

### L6. Rate limits fail open when redis-kc is unavailable
- **Location:** `security/ratelimit.py:94-97` (`except RedisError: return`).
- **Scenario:** while redis-kc is down or full (see M3), sign-in, `api` and key-creation limits are off. Keycloak
  still enforces brute-force protection, so the effect is limited. This is documented in the module docstring but not
  in a cycle decision; record it as an accepted risk or fail closed for the `keys` bucket.
- **Test exists:** no.

### L7. Redis has no authentication and the compose network is flat
- **Location:** `ops/compose.yaml:149-168` (`redis`, `redis-kc` without `requirepass`/ACL). All services share the
  default network.
- **Scenario:** a compromise of LiteLLM (which handles untrusted model traffic) or of any other container gives
  read/write access to redis-kc. That includes the membership mirror (`kc:user:*` `is_admin`/`group_id`, read by
  `keyauth.py:125-139` and the plugin's group isolation), login transactions (PKCE verifier and nonce in plaintext,
  `web_auth.py:71-81`) and the ledger. Postgres and Keycloak's internal port are also reachable from every container.
- **Fix:** give redis and redis-kc ACL users with passwords, put the redis-kc login keys under a separate ACL, and
  split networks (edge: proxy↔api/litellm/keycloak; data: postgres/redis only from their consumers).
- **Test exists:** no.

### L8. `ops/upgrade.sh` verifies a tag, then pulls and runs by tag (TOCTOU)
- **Location:** `ops/upgrade.sh:47-57`. The script runs `cosign verify image:$VERSION`, then `docker compose pull` and
  `up` by tag (`compose.prod.yaml` uses tags). The cosign helper image is also referenced by tag
  (`upgrade.sh:23`).
- **Scenario:** an attacker who can push to the registry (stolen token, not the signing identity) moves the tag
  between verify and pull. The unsigned image then runs.
- **Fix:** resolve and verify the digest (`cosign verify image@sha256:…`) and write `image@digest` overrides for
  compose. Pin the cosign image by digest.
- **Test exists:** `tests/integration/test_release_upgrade_signed.py` covers unsigned tags, not the race.

### L9. A release can ship with an empty updater public key
- **Location:** `client/src-tauri/tauri.conf.json:35` (`"pubkey": ""`). `release.yml:200,206` takes
  `vars.TAURI_UPDATER_PUBKEY` without checking that it is set.
- **Scenario:** if the repository variable is missing, every shipped app has no key and can never self-update.
  Signature checks fail, so this fails closed but silently. Users stay on old (possibly vulnerable) builds.
- **Fix:** add `test -n "$UPDATER_PUBKEY"` in the build step, and have `startup-smoke.sh` assert the embedded key.
- **Test exists:** no.

### L10. The audit table's append-only rule can be bypassed by the app's own DB role
- **Location:** the trigger in `db/migrations/versions/0001_initial_schema.py:14-27`. The database and tables are
  owned by the app role (`ops/postgres/init-databases.sh:8-9`; `migrate` uses the same credentials). The trigger
  allows any role to DELETE rows older than 1 year, and the separate `keyconnect_audit_purge` role is not enforced.
- **Scenario:** an attacker with the app's DB credentials (or a future SQL injection) can `ALTER TABLE … DISABLE
  TRIGGER` or drop it and erase audit history. This breaks D14's "younger rows can't be deleted, purged by a separate
  DB role".
- **Fix:** make a dedicated migration owner role own `audit_events`. Grant the app role only `INSERT, SELECT`, and the
  purge role `DELETE`. Check `current_user = 'keyconnect_audit_purge'` in the trigger.
- **Test exists:** append-only behaviour yes (migrations tests); ownership and bypass no.

### L11. Admin web sessions see all groups' KPIs without a second factor, and the master realm is public
- **Location:** `routes/kpi.py:204-207` (`scope=all` needs only `is_admin` from a normal web session, with no
  `acr`/2FA requirement) and `routes/web/me.py:63-69` (group list). Caddy forwards `/auth/realms/master/*` on the main
  host (`Caddyfile:96-102`; probe: `/auth/realms/master/protocol/openid-connect/token` is proxied), including
  `admin-cli` password grants.
- **Scenario:** a phished admin password (M6) exposes every group's usage without passing the OTP step-up. Master
  realm login and token endpoints are open to online guessing (the bootstrap password is 48 random hex characters, so
  the risk is low).
- **Fix:** confirm that cross-group KPI read without a second factor is accepted (D12), or require `acr ≥ 2` on the
  web session for `scope=all`. Block `/auth/realms/master*` on the main host (it is reachable on `kcadmin.` behind the
  gate).
- **Test exists:** no.

---

## Verified OK
- **Caddy perimeter** (`caddy adapt` + live probes): guards run first. `/internal/*`, `/INTERNAL/…`, `/%69nternal/…`
  and `//internal/…` give 404. `/auth/admin*`, including `ADMIN`, `%61dmin`, `realms/%2e%2e/admin`, `realms/../admin`,
  `//admin` and `admin;x`, gives 404. Encoded slashes give 400 except `GET /v1/models/{id}`. Only `POST
  /v1/{responses,chat/completions,messages}` reach LiteLLM, other `/v1` paths give 404, and LiteLLM management paths
  on the main host give 404 (case and percent variants too). An empty `KEYCONNECT_TRUSTED_PROXIES` trusts nobody, and
  Caddy overwrites client `X-Forwarded-*`. `admin off`. `forward_auth` is fail-closed and strips client
  `X-KeyConnect-User`.
- **Admin gate:** `/internal/authz` accepts only the two admin hosts (`gate.py:23-26`). Sessions are host-scoped
  (`sessions.load(..., host)`). Role and session are re-checked on every request, and the session is revoked on role
  loss (`internal_authz.py:45-52`). The seat limit applies on the gateway host. Issuing a session needs `acr ≥ 2` with
  a one-time step-up, `max_age` 12 h and `auth_time` (`web_auth.py:231-270`). The realm LoA flow requires OTP at
  level 2 and makes unenrolled admins enrol.
- **BFF:** `__Host-` cookies are Secure + HttpOnly; the session is Strict, the login transaction Lax, 10 minutes. State
  uses `compare_digest`, the transaction is single-use (atomic `HGETALL`+`DEL`), and nonce and PKCE are S256. The
  `safe_return` open-redirect guard holds. The session id is stored as an HMAC. CSRF is an HMAC of the session id and
  is required on every state-changing `/api/web/*` route (logout, device revoke, key create and revoke). Refresh is
  single-flight with a redis lock and revokes the session on `invalid_grant`. Disabled users are refused via the
  membership store.
- **JWT checks:** RS256 pinned, issuer pinned, `kid` from the realm JWKS. Desktop tokens need `azp` = desktop client
  and `typ=Bearer`. Revoked device `sid`s are refused at once.
- **Keycloak events:** the HMAC uses `compare_digest`, an empty secret rejects everything, and replay only triggers a
  re-read.
- **Provider login (D6):** S256 PKCE. Verifier and state are sealed with AES-GCM. The state hash is bound to user and
  login, single use under a row lock, with a 10-minute TTL. At most 3 pending logins per user, serialized with a user
  row lock. The loopback scheme, host, port and path must match exactly, and userinfo is rejected. A re-login must
  return the same provider account id. OAuth duplicates get a generic, audited answer limited to 5 per hour. Provider
  error text is not logged (only `kind`).
- **Crypto:** AES-256-GCM with a random 96-bit nonce per seal, key ids and decrypt-only old keys. The key must be
  exactly 32 bytes.
- **`outbound.fetch`:** host allowlist, https only, every resolved address `is_global`, connection to the pinned IP
  with SNI and certificate checked against the name, no redirects, 30 s timeout, cap on decoded bytes.
- **LiteLLM request-body safety (pinned 1.109.1):** client `api_base`/`base_url`/`user_config`/`model_list`/fallback
  URLs are refused, and the old "`api_key` present" bypass is removed (`auth_utils.py:733-830`). No
  `allow_client_side_credentials` in `ops/litellm/config.yaml`.
- **Plugin:** group isolation in `routing.decide` (`group_id` equality + candidate deployment + allow-list,
  `routing.py:152-156`); degraded mode is limited to the caller's own accounts. Strategy install fails closed (503,
  `hooks.py:186-198`). `kc_user` metadata is required. Proxy `X-Forwarded-*` headers are stripped before the provider.
  Response cache is set to `no-cache`/`no-store`. The provider-text logscrub runs inside LiteLLM.
- **Releases and downloads:** version and file-name regexes (no traversal), HMAC-signed 5-minute URLs checked with
  `compare_digest`, plus a web session.
- **Web and desktop UI:** escaping templating with no `raw()` use in `server/web` or `client/ui`. The chart tooltip
  is escaped. Keycloak theme messages use `kcSanitize`. API responses get a strict CSP (no inline script or style),
  `frame-ancestors 'none'`, HSTS, nosniff and `no-referrer`. CORS allows only the site origin.
- **Desktop (Tauri):** strict CSP, `freezePrototype`, `core:default` capability only. The `api` proxy is restricted to
  `/api/app/` with no `..`, `?` or `#`. Authorize and device URLs must be https with no userinfo. The loopback binds
  127.0.0.1 and ::1 only, accepts exact path + state, and answers late requests with 404. The server must have a
  same-origin `https` issuer under `/auth/`. Deep links read only `server` (https, no credentials) and need
  confirmation for a new server. Refresh tokens live in the OS keychain and are wiped on a refused refresh. The updater
  refuses downgrades (semver) and checks minisign before installing; .deb/.rpm only show a notice.
- **Secrets hygiene:** compose requires every secret (`:?`); `dev-env.sh` generates random values with `chmod 600`;
  gitleaks runs in CI. Images are pinned by digest in compose, and cosign uses keyless identity verification in
  `upgrade.sh`.
- **Dependencies:** `npm audit --omit=dev` (server/web, client) found 0. `pip-audit` (API runtime lock) found 0. The
  release gate runs `osv-scanner` (`.github/scripts/audit_gate.py`).
