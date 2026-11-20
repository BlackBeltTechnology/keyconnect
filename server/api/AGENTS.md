# server/api

`keyconnect-api` (FastAPI, uv): web client, KPI API, BFF sessions, auth gate, catalog, provider OAuth,
LiteLLM sync and reconcile (design D16). Tests: `uv run pytest server/api`. Ownership per file and
contract rules: `docs/architecture.md`. Paths below are under `src/keyconnect_api/` unless shown.

| File | Purpose |
|---|---|
| `pyproject.toml` | Service package; deps fastapi, uvicorn, keyconnect-plugin (workspace), sqlalchemy, asyncpg, psycopg, alembic, redis, httpx, cryptography, python-multipart, pyjwt[crypto]. |
| `openapi.json` | Generated HTTP contract (`uv run python -m keyconnect_api.openapi`); test keeps it equal to the app; Rust client source. |
| `__init__.py` | Package marker, `__version__`. |
| `app.py` | `create_app(web_dist=None)`: error handler, `routes.ROUTERS`, the web client (`KEYCONNECT_WEB_DIST`) with history-path fallback (`WebClient`: page paths -> `index.html`, API prefixes keep 404), CORS (own origin only), `SecurityHeaders`; lifespan = `services.lifespan`.; `RequestGuard` innermost (body caps, API key before the body). |
| `auth.py` | `Principal` + `require_group()`; `resolve()` (membership store, unknown user synced once); deps `web_principal` (session cookie, idle/absolute, single-flight refresh), `web_csrf`, `app_principal` (desktop bearer, `azp`, then 426); `WebUser`, `AppUser` (WP-websec). |
| `errors.py` | `KeyConnectError(status, Code, message, headers, extra)`, `Code` (`keyconnect_*`), envelope (OpenAI or Anthropic shape, `extra` fields inside `error`), `x-keyconnect-origin: gateway`, helpers (`unauthenticated`, `forbidden`, `unavailable`, `rate_limited`), `ERROR_RESPONSES`.; `too_large` (413), public `handle` (middleware renders the envelope). |
| `audit.py` | `record(session, *, actor, action, source, object_type, object_id, group_id, before, after)` (frozen): adds one `audit_events` row in the caller's transaction (WP-sync). |
| `identity/` | Membership store, Keycloak client, sync, mirror (WP-sync); see `identity/AGENTS.md`. |
| `sharing/` | Asks, gifts, queue, sharing settings, bound clamps, app events outbox, sweeper (WP-sharing); see `sharing/AGENTS.md`. |
| `kpi/` | Request-stream consumer, KPI queries and buckets, ledger reads, Artificial Analysis insight, 90-day purge (WP-kpi); see `kpi/AGENTS.md`. |
| `litellm_admin/` | LiteLLM client, teams, keys, seats, reconcile (WP-sync); see `litellm_admin/AGENTS.md`. |
| `jobs.py` | `python -m keyconnect_api.jobs {migrate|model-map-init}`; migrate = `alembic upgrade head` on `KEYCONNECT_DATABASE_URL` (1 if unset); model-map-init still a no-op. |
| `keyauth.py` | `api_key_principal` / `ApiKeyUser` for keyconnect-api's `/v1` routes: Bearer or `x-api-key`, LiteLLM `/key/info` cached 15 s (deleted/blocked/expired = 401), owner `kc_user`, group from redis-kc `kc:user:*`; `on_bust` + `start`/`stop` listener on `Channel.KEY_CACHE`; `redis_kc()`, `configure`/`set_clock` for tests (WP-gateway).; rate limits `keyip` (every call), `key` (per key), `keyfail` (unknown keys per IP, checked before the lookup), unknown keys negative-cached 15 s; principal memoised on the request. |
| `outbound.py` | Outbound fetch guard: `fetch(url, Policy(hosts, max_bytes, timeout_s=30))` https only, allowlisted host, all resolved addresses public, connects to the validated IP (Host + SNI keep the name, TLS verified), no redirects, decoded-body cap; `OutboundRefused` (before connecting) / `OutboundFailed`; logs `keyconnect.outbound` (WP-gateway).; `Policy.private_ok` (tests only) and `content=` (form bodies) for provider calls (accounts `ProviderClient`). |
| `catalog/__init__.py` | Catalog package marker (WP-gateway). |
| `catalog/rules.py` | Pure catalog rules: `normalise` (models.dev -> `Entry`, `Invalid`), `validate` (first run >= 1000, > 10% gone / > 25% changed rejects, `accept_next`), `apply_bounds` (price 0..<1000 USD/M, tokens <= 10M, last good kept; >50% `big_change`), `merge` (LiteLLM base + models.dev wins, OpenRouter gaps, tiers/cache kept, `tiers_kept`).; `merge(..., aliases)` also writes `<backend>/<model>` for models served through another dialect (GLM -> `anthropic/glm-*`). |; `provider_meta` (models.dev provider name, env, api, doc).
| `catalog/served.py` | Live served model map in this process: `install(payload)`, `version()`, `body()` (served bytes), `lookup(model_id)` (prefixed, then LiteLLM bare key) (WP-gateway). |
| `catalog/runtime.py` | Catalog runtime (WP-gateway): `download` (guarded fetch, JSON/schema -> `Rejected`), `run_once` (models.dev validate/bounds, acceptNext once, OpenRouter gaps, merge on the digest's base, live `served_maps` row), `ensure_live`, `sync_live`, `reload_replicas`/`reconcile` (3 retries 10 s, `reconcile_drift`), service `catalog` (hourly under a redis-kc lock, MAP_VERSION listener). `backend_aliases()` from the provider definitions. |; `md-providers` version per accepted download, `load_providers` (`<digest>/providers.json`), `refresh_generated` (startup + every run) and the `kc:cfg:base_hosts` mirror.
| `gateway/__init__.py` | Gateway-side services package marker. |
| `gateway/signals.py` | Signal-stream dispatcher (shared; built by WP-accounts): `register(kind, handler)`, `Dispatcher` (XREADGROUP `keyconnect-api`, ack after the handler succeeds, failed entries retried on the next pending scan, kinds without a handler stay pending, malformed/newer known kinds logged + acked), `start`/`stop` in `services.py`. |
| `gateway/compat.py` | Claude Code compat settings mirror: validates `compat.claudeCode` of `KEYCONNECT_CONFIG_FILE` with the plugin's `claude_code.parse` and writes `kc:cfg:compat` (start + every 30 s; invalid = error log, last mirrored stays); service `compat-mirror`. |
| `gateway/durable.py` | Durable ledger state (WP-gateway): signal handlers `cooldown` (upsert/delete `cooldowns`, older signal ignored) and `empty_output` (`EMPTY_OUTPUT` counter); `rehydrate_cooldowns` (running rows -> `kc:cool:*`, live keys kept), `rehydrate_all` (cooldowns, `kc:acct` via `accounts.store.mirror`, sharing `remirror_all`, identity `mirror.rehydrate` last = `kc:mirror:ready`), `watch_step` (every 2 s: ready gone = redis-kc came back empty), service `ledger-rehydrate`. |
| `openapi.py` | `render(app)`, `OUT`; `main()` writes `server/api/openapi.json`. |
| `services.py` | Shared hook: `register(name, start, stop)`, `lifespan` for `create_app` runs registered background services (identity sync, key-cache bust listener); skipped without `KEYCONNECT_DATABASE_URL`. |
| `settings.py` | `Settings` dataclass, one field per env var (env name, default, doc; secrets no default, hidden from repr); `load(env)`, `require(name)` -> `MissingSetting`, `VARS`; `origin`, `admin_hosts`. |
| `db/__init__.py` | `sync_url` (psycopg) / `async_url` (asyncpg) from a `postgresql://` URL. |
| `db/models.py` | SQLAlchemy 2 models of every KeyConnect table, sections per owner WP, naming convention. |
| `db/migrate.py` | Programmatic Alembic config (`keyconnect_api.db:migrations`), `upgrade_head(url, version=KEYCONNECT_VERSION)` (skips an unknown newer revision, records `settings` `schema.release` = newest semver), `check_rollback`/`guard_start` (registered first in `services.py`): more than one minor below `schema.release` -> `RollbackRefused` "rollback beyond one minor; restore the backup"; `dev` never checks. `downgrade_base(url)`. |
| `tests/unit/test_release_rollback.py` | L1 rollback guard on throwaway Postgres (record, newer revision left as is, -2 minors / major refused, api start guard). |
| `db/migrations/env.py` | Online-only Alembic env, target `models.Base.metadata`, `compare_type`. |
| `db/migrations/script.py.mako` | Revision template. |
| `db/migrations/versions/0001_initial_schema.py` | Initial schema + `audit_events` append-only trigger. Frozen. |
| `db/migrations/versions/0002_wp_kpi_pinned.py` | WP-kpi: `request_events.pinned` (sticky hit rate denominator). |
| `db/migrations/versions/0003_wp_kpi_rollup.py` | WP-kpi: `request_rollup` / `request_rollup_hist` (3600 s and 86400 s buckets), `kc_rollup_bin`, statement triggers on `request_events` insert/delete, backfill (P311). |
| `db/migrations/versions/0004_api_key_names.py` | API keys: listed duplicate names per user renamed " (2)", " (3)"…, then partial unique index `uq_api_keys_user_name` (user_id, name) WHERE status <> 'revoked'. |
| `db/migrations/versions/0005_account_plan.py` | Accounts: `plan_name` (detected plan; NULL not read yet, backfilled by the runner), `fee_by_owner`, `provider_email` (owner only). Expand only. |
| `routes/__init__.py` | `ROUTERS` in mount order; route classes. |
| `routes/common.py` | `StrictBody` (extra=forbid), `Unit`, `Plan`, `AccountStatus`, `Duration`, `Person`, `Group`, `Window`. |
| `routes/public.py` | `GET /healthz` (live), `GET /api/public/config` (issuer, client ids, `API_VERSION`, `FEATURES`, minAppVersion, manifest URL). |
| `routes/releases.py` | WP-release. Files in `KEYCONNECT_DOWNLOADS_DIR/<version>/` named by the release (`KeyConnect-<v>-<x64|arm64>.dmg/.AppImage/-portable.zip`, `KeyConnect-Setup-<v>-<arch>.exe`, `keyconnect_<v>_<amd64|arm64>.deb`; update files `.app.tar.gz`, Setup.exe, AppImage) (+ `.sig` update signatures, `.asc` GPG, `SHA256SUMS`, `keyconnect-gpg.asc`, `gpg-fingerprint.txt`). Public `/updates/latest.json` (Tauri v2 manifest, own origin, 404 without files) and `/updates/{v}/{f}` (update files, `.sig`, SHA256SUMS, key only); `/downloads/{v}/{f}?expires=&sig=` HMAC (`KEYCONNECT_DOWNLOAD_URL_SECRET`) + web session, 5 min (403 bad/expired, 401 no session); `/api/web/downloads` lists installers with fresh signed URLs + `sha256sums_url`. |
| `routes/web_auth.py` | BFF sign-in `/api/web/auth/{login,callback,logout}` (login record per browser binding + state in redis-kc, `kc:api:loginbind` pending set; `__Host-kc-login` holds the binding and is cleared with the last pending sign-in; protocol via `security/oidc.py` Authlib; session cookie), `/api/web/auth/gate/{login,callback}` (`acr` below 2 -> one step-up round to Keycloak, then 403), `POST /api/keycloak/backchannel-logout` (realm-signed, `iat` within 2 min, `jti` once via `kc:api:logoutjti:{jti}`). |
| `routes/web/__init__.py` | Browser-class router assembling `me`, `keys`, `accounts`. |
| `routes/web/me.py` | `GET /api` 301 to `/api-access`; `/api/web/me` (user, group, csrf, open asks, admin-only `groups`); `/api/web/devices` list and revoke (Keycloak offline session deleted). |
| `routes/web/keys.py` | `/api/web/access`; `/api/web/keys` list (revoked excluded), create (secret once; name unique per user, case-insensitive, 409 `keyconnect_conflict` under the sync lock; DB race loser 409 + its LiteLLM key purged), revoke = delete (block, background `/key/delete`, row kept revoked) (WP-sync). |
| `routes/web/accounts.py` | `/api/web/accounts`, `/api/web/accounts/{id}` read-only (WP-accounts). |
| `routes/kpi.py` | `/api/web/kpi/{overview,cost,performance,reliability,accounts,people,model-insight}` with response models (WP-kpi). |
| `routes/app/__init__.py` | Desktop-class router assembling `session`, `events`, `accounts`, `sharing`. |
| `routes/app/session.py` | `/api/app/me`, `/me/notifications`, `/device` (upsert by Keycloak session id), `/signout` (offline session deleted). |
| `routes/app/events.py` | `/api/app/events` SSE or `?since=` JSON page (WP-sharing). |
| `routes/app/accounts.py` | `/api/app/providers`, `/accounts` (list, API-key add, disconnect), `/logins` start/status/redirect/cancel (WP-accounts). |
| `routes/app/sharing.py` | `/api/app/accounts/{id}/sharing`, `/gifts`, `/queue`, `/group/accounts`, `/asks`, `/asks/{id}/answer` (WP-sharing). |
| `routes/models_v1.py` | `GET /v1/models`, `/v1/models/{model_id:path}` (reachable = own, sharing or live-gift accounts of the group, status active/refresh_failing; metadata from `catalog.served`; Anthropic shape on `anthropic-version`; bare ids via `keyconnect_plugin.aliases`), `/internal/model-cost-map.json` (501, WP-gateway). |
| `routes/count_tokens.py` | `POST /v1/messages/count_tokens` (WP-gateway): `routing.decide` on a read-only `state.load` snapshot (no reservation), `credentials.credential_for`, forward to Anthropic (`anthropic/*` only; OAuth = Bearer + oauth beta) through `outbound.fetch` (https, api_base host, public address, no redirects); seams `transport`, `resolver`. |
| `routes/keycloak_events.py` | `POST /internal/keycloak-events` (`KeycloakEvent`): HMAC check first (401 `keyconnect_invalid_signature` + log), then 202 and a background re-read via `identity.service` (user events -> `Sync.user`, group events -> `groups()` + member resync) (WP-sync). |
| `security/` | WP-websec: OIDC, BFF sessions, app version, headers; see its `AGENTS.md`. |
| `routes/internal_authz.py` | `GET /internal/authz` forward_auth for the admin hosts: gate session (host-scoped), role and seat re-check (seat refusals logged), blocked LiteLLM logins, `gate_access_log`, `X-KeyConnect-User` (WP-websec). |
| `tests/unit/gateway/conftest.py` | WP-gateway L1 fixtures: throwaway Postgres (docker, session) migrated to head, `sessions` per test. |
| `tests/unit/gateway/test_gateway_compat.py` | L1 compat mirror: defaults without file/section, validation refusals keep the last copy, change mirrored (fakeredis; Docker-free). |
| `tests/unit/gateway/test_gateway_durable.py` | L1 cooldown persistence from signals, empty-output count, cooldown rehydration, rehydrate-all on an empty redis-kc (gate state before `kc:mirror:ready`). |
| `tests/unit/test_smoke.py` | L1 exemplar: healthz, job usage error, static web mount. |
| `tests/unit/test_release_backup.py` | L1 backup retention: runs `ops/backup/backup.sh prune` on a temp dir (13.24). |
| `tests/unit/test_release_routes.py` | L1 releases routes over a temp downloads dir, fakeredis test clock, overridden web principal. |
| `tests/unit/test_settings.py` | Defaults, secrets fail at use and stay out of repr, every env var documented. |
| `tests/unit/test_db.py` | Required tables, secrets as blobs/hashes, URL drivers, migrate job wiring. |
| `tests/unit/test_migrations.py` | Docker Postgres 18 round trip: upgrade = models, audit append-only, downgrade, upgrade; 0004 renames listed duplicate key names. Skips without Docker. |
| `tests/unit/test_routes.py` | Every spec'd endpoint exists in one route class, stubs 501 (401 behind a credential) with envelope, Anthropic error shape, `/api` redirect, committed openapi.json current. |
| `tests/unit/test_gateway_count_tokens.py` | WP-gateway: count_tokens forward (own group only, no redis writes, OAuth vs API-key headers, credential skip, 503, provider error pass-through, outbound guard: http / private / metadata address / redirect refused). |
| `tests/unit/test_gateway_models.py` | WP-gateway: keyauth (401/403, cache 15 s, bust by key or user, deleted keys) and `/v1/models*` (reachable list, Anthropic shape, slash/bare/ambiguous ids). |
| `tests/unit/test_websec_v1_hardening.py` | Security review 14.2 M2/M5: 413 body caps (declared, chunked, count_tokens 32 MB), API key before the body, negative key cache, `keyfail`/`keyip`/`key` limits (count_tokens counts once), body field length caps. |
| `tests/unit/websec/` | WP-websec L1 tests (BFF, desktop bearer, public, headers); see its `AGENTS.md`. |
| `tests/unit/test_gateway_outbound.py` | WP-gateway: outbound guard (private/link-local/loopback/ULA refused with 0 connections, http and unlisted hosts, pinned IP + SNI, redirect, TLS failure, size cap, gzip). |
| `tests/unit/test_gateway_attribution.py` | WP-gateway: attribution reconcile scenarios (E245, spec 72/65 and 60/75) against `kpi.ledger.split`. |
| `tests/unit/test_gateway_catalog_runtime.py` | WP-gateway: catalog runtime with Docker Postgres (size cap, time limit, first run, last good copy, mass disappearance, acceptNext once, digest rebuild, replica reload/retry/alert). |
| `tests/unit/test_gateway_catalog.py` | WP-gateway: catalog rules E148-E156 (normalise, schema, first run, thresholds, accept-next, bounds, big change, merge). |
| `tests/unit/test_gateway_signals.py` | Signal dispatcher on fakeredis: dispatch by kind + ack, unknown kinds stay pending, failed handler retried, malformed/newer acked, registry. |
| `tests/unit/sync/` | WP-sync L1 tests (identity, litellm_admin); see its `AGENTS.md`. |
