# ops

Docker Compose stack and operator scripts (design D16).

| File | Purpose |
|---|---|
| `api/Dockerfile` | keyconnect-api image: node stage builds `server/web` → `/web`; uv sync `--package keyconnect-api` → `/venv`; non-root uid 10001; healthcheck `/healthz`. |
| `backup/Dockerfile` | `postgres:18-alpine` + `age`; entry `backup.sh`. |
| `backup/backup.sh` | Nightly `pg_dump -Fc` of litellm/keyconnect/keycloak, encrypted to `BACKUP_AGE_RECIPIENT`; `backup.sh now` dumps once. Retention/alerts: release-deployment group. |
| `brand/` | LiteLLM admin site branding (WP-websec), mounted read-only at `/brand` in litellm: `logo-light.png`, `logo-dark.png` (`UI_LOGO_PATH`, `UI_LOGO_PATH_DARK`; PNG, no SVG), `favicon.ico` (`LITELLM_FAVICON_URL`). Placeholders until the KeyConnect artwork exists; keep the names. |
| `caddy/Caddyfile` | Dev proxy, HTTP only (WP-websec). Main host: GET `/v1/models*` and POST `/v1/messages/count_tokens` → api; POST responses/chat/messages → litellm; other `/v1/*`, LiteLLM management/UI paths, `/auth/admin*`, `/internal/*` 404; `/auth/*` → keycloak; rest → api. Encoded slash outside `/v1/models/` 400. Admin hosts `gateway.`/`kcadmin.`: `/api/web/auth/gate/*` → api, everything else behind `forward_auth /internal/authz` → litellm / keycloak. `KEYCONNECT_TRUSTED_PROXIES` (default none); access log without query strings or credential headers. |
| `compose.test.yaml` | Test overlay: `fake-provider` (19000), `KEYCONNECT_TEST_CLOCK=1`, internal ports on 127.0.0.1, overridable by `KC_PORT_*` (litellm 14000, api 18000, redis-kc 16379, keycloak 18081), profile `replicas` adds `litellm-b` (14001). |
| `compose.yaml` | Dev stack (D16): proxy, litellm, keyconnect-api, keycloak, postgres (3 DBs), redis, redis-kc (noeviction, AOF), backup, one-shots migrate/model-map-init/installers-init. Only proxy published (127.0.0.1:`KEYCONNECT_HTTP_PORT`, default 8480). Images pinned by digest. |
| `test-stack.sh` | Side-by-side test stacks: `test-stack.sh env N` prints exports (project `keyconnect-sN`, ports +10·N); `test-stack.sh N <compose args>`. |
| `dev-env.sh` | Writes `ops/.env` (random dev secrets, `KEYCONNECT_DOMAIN=localhost`) and `ops/.backup-identity.txt` if absent; on an existing `.env` appends only the template keys it lacks (rerun after pulling new secrets). |
| `keycloak/Dockerfile` | Keycloak by digest, `kc.sh build` (postgres, health, `/auth` path) with theme + SPI, realm export copied to `data/import`, `start --optimized --import-realm` (existing realm kept). |
| `keycloak/realm/keyconnect-realm.json` | Realm `keyconnect` (WP-sync): events listener `keyconnect-events`, session values, `keyconnect-admin` composite (realm-management manage-users, view-users, query-groups, query-users), clients `kc-web`/`kc-gate`/`litellm-admin` (confidential), `kc-desktop` (public, loopback), `kc-sync` (service account, view-only, `kc-admin-api` scope: the admin API's audience check since 26.8.2). `${KC_REALM_*}` and client secrets are env placeholders. WP-websec additions: browser flow `keyconnect browser` with step-up (`acr.loa.map` pwd=1, mfa=2: level 1 password + OTP if configured, level 2 OTP with enrolment), `kc-sessions` service account (manage-users, device revocation), kc-gate back-channel logout. |
| `keycloak/spi/` | `keyconnect-events` SPI (Java 21, Maven, built + unit-tested in the Dockerfile `spi` stage): admin/user events -> HMAC-signed POST to `KEYCONNECT_EVENTS_URL` after commit (HTTP/1.1); `EventMapper` is the pure mapping, `EventMapperTest` shares the signature vector with `identity/signature.py`. |
| `keycloak/theme/keyconnect/` | KeyConnect login theme (WP-theme), see its `AGENTS.md`. |
| `litellm/Dockerfile` | `FROM` LiteLLM 1.109.1 digest + `keyconnect-plugin` wheel via `uv pip install --no-deps`; one worker; config `/app/keyconnect-config.yaml`. |
| `litellm/config.yaml` | No static models; callbacks `keyconnect_plugin.hooks.proxy_handler_instance`; `custom_provider_map` `kc_gemini_code_assist`; `drop_params: false`, `modify_params: false`, `num_retries: 1` (strategy skips failed deployments, spike 2.2), `disable_cooldowns: true`, `store_prompts_in_spend_logs: false`, `store_model_in_db: true`. |
| `postgres/init-databases.sh` | Creates roles + DBs litellm, keyconnect, keycloak from `PG_PASSWORD_*`. |
