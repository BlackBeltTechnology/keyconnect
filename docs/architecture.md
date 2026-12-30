# KeyConnect architecture and wave contracts

Source of truth for how the system is cut into work packages (WPs) and the contracts between them,
frozen in wave 0 of `openspec/changes/archive/2026-11-20-build-keyconnect-gateway`. Design decisions (D1 to D17) and spike
results stay in `design.md`; this file says where they live in the code. Changing a contract follows
"Shared files and contract changes" below.

## 1. Components and data flow

```
client (pi, Codex, Claude Code, SDK) ──HTTPS──> Caddy (proxy) ──POST /v1/{responses,chat/completions,messages}──> LiteLLM (+ keyconnect-plugin)
browser ─────────────────────────────> Caddy ── / , /api/web/*, /api/public/*, /updates, /downloads ─> keyconnect-api
desktop app (Tauri) ─────────────────> Caddy ── /api/app/* (bearer), GET /v1/models*, POST /v1/messages/count_tokens ─> keyconnect-api
admin hosts gateway./kcadmin.<domain> ─> Caddy forward_auth /internal/authz ─> LiteLLM admin UI / Keycloak console
browser sign-in ─────────────────────> Caddy ── /auth/* ─> Keycloak (+ KeyConnect theme)

LiteLLM plugin ──reads/writes──> redis-kc (ledger)  <──mirror/rehydrate── keyconnect-api ──> Postgres keyconnect
LiteLLM plugin ──XADD──> redis-kc streams ──XREADGROUP──> keyconnect-api ──> request_events, cooldowns
keyconnect-api ──/model/*, /key/*, /team/*, /reload/*──> LiteLLM (internal network, master key)
keyconnect-api ──kc-sessions service account──> Keycloak admin API (users, sessions, stored `LOGIN_ERROR` events)
keyconnect-api ──SSE /api/app/events (app_events outbox)──> desktop app
```

- **Model request.** Caddy forwards the three inference paths to LiteLLM. LiteLLM authenticates the virtual
  key. The plugin's pre-call hook validates (dialect items, bare ids, ignorable fields) and only rejects. The
  KeyConnect routing strategy picks the account from redis-kc alone (membership, rules, queue, gifts, limit,
  taper, leftovers, fair split, pins, cooldowns), reserves in the account's unit, and returns the deployment.
  Inside the group's spare tokens it ranks the allowed accounts by the group's spare order (`keyconnect.sharing`
  `spareOrder`, default: binding window reset earliest first, then most headroom; pins and account id break ties).
  `routing.explain` is the same decision with a trace and no writes (the plugin's "Who answers?" page).
  Hooks settle or release the reservation, observe quota headers, classify failures (spike 2.9), guard
  output (spike 2.14) and write one `RequestEvent` per request. `/v1` never calls keyconnect-api.
- **Everything else** is keyconnect-api: BFF sessions, desktop API, KPIs, provider OAuth and refresh,
  catalog and served cost map, LiteLLM sync and reconcile, Keycloak membership sync, sharing, notifications.
- **State.** Postgres `keyconnect` is the system of record. redis-kc holds the live ledger: durable keys are
  a mirror written by keyconnect-api on every change and rehydrated at start; pins and reservations are
  ephemeral. LiteLLM's own Postgres and Redis are LiteLLM's; KeyConnect writes them only through LiteLLM's
  management API and reads only the spend tables (read-only role, cost cross-check).
- **Sizing (gateway).** One LiteLLM worker per container (D16); scale by replicas. Measured by
  `tests/integration/test_gateway_perf.py::test_added_latency_under_load` (P110/P207, instant fake provider, dev
  host: Docker Desktop on macOS): a replica serves about 79 rps without the plugin and 72 rps with it (plugin
  capacity cost about 9%, 1.9 ms CPU per request; `route()` p50 about 1.7 ms). Replicas needed =
  peak rps / (0.7 x measured plugin-on capacity per replica); at that 70% utilization KeyConnect adds no measurable
  p95/p99 latency (within 10 / 25 ms). Re-measure on the production host: capacity is host-bound.

## 2. Work packages and ownership

Every file has exactly one owner WP. Only the owner edits it; others ask through the rule in section 3.
Task ids: a WP owns its primary group ranges minus the listed exceptions, plus the listed extras.

| WP | Wave | Tasks owned | Owns (paths) |
|---|---|---|---|
| WP-gateway | 1 | 3.1-3.96, 4.1-4.32, 7.2-7.3 and group-7 tests not listed elsewhere; extras 10.3 (SSRF guard half), 10.37-10.40, 10.52, 10.82. Not: the 3.x exceptions below | `server/plugin/**` (strategy, hooks, output guard, failure classifier, conversation keys, capability table, quota maths, `ledger/lua/*.lua`, `ledger/ops.py`; contracts `ledger/keys.py`, `ledger/client.py`, `events.py`); api `keyauth.py`, `jobs.py`, `outbound.py` (SSRF guard), `catalog/**`, `gateway/**` (reservation reaper, signal-stream consumer, cooldown rehydrate), `routes/models_v1.py`, `routes/count_tokens.py`; `ops/litellm/**`, `tests/spikes/` (retired spike stacks: archive); `tests/conformance/**`, `tests/spikes/**`, `tests/integration/fake_provider/**`, `tests/integration/test_gateway_*.py` |
| WP-sync | 1 | 5.1-5.4, 5.6-5.101 (identity, litellm-admin tests); extras 3.29, 3.31-3.35, 3.85-3.87. Not: WP-websec and WP-sharing exceptions in group 5 | api `identity/**` (membership store, Keycloak admin client, 5-minute sync, event handling, redis-kc mirror of users/groups/rules), `litellm_admin/**` (management client, teams, keys, admin seats, reconcile, write log, model group guard), `audit.py`, `routes/web/keys.py`, `routes/keycloak_events.py`; `ops/keycloak/Dockerfile`, `ops/keycloak/realm/**`, `ops/keycloak/spi/**` (Java `keyconnect-events`); `tests/integration/test_sync_*.py` |
| WP-theme | 1 | 10.4; extras 10.23, 10.24, 10.58, 10.62, 11.26-11.28, 11.43 | `ops/keycloak/theme/keyconnect/**`; `tests/e2e/theme.spec.ts` |
| WP-web | 1 | 11.1-11.42 except the WP-theme ids | `server/web/**`; `tests/e2e/**` except `theme.spec.ts` |
| WP-accounts | 2 | 6.1-6.58, 7.1; extras 3.27, 3.36-3.40, 3.52, 7.4, 7.13, 7.40, 7.58 | api `accounts/**` (provider definitions as data `accounts/providers/*.json`, OAuth + PKCE, device code, token crypto, refresh and keep-alive, quota fetchers, deployment writes, allow-lists), `routes/app/accounts.py`, `routes/web/accounts.py`; `tests/integration/test_accounts_*.py` |
| WP-sharing | 2 | 8.1-8.48; extras 5.14, 5.86, 7.5, 7.6, 7.36-7.39, 7.51 | api `sharing/**` (asks, gifts, queue, sharing settings, clamps, `sharing/notify.py` outbox), `routes/app/sharing.py`, `routes/app/events.py`; `tests/integration/test_sharing_*.py` |
| WP-kpi | 2 | 9.1-9.51; consumer half of 3.5 (ticks 3.5, 3.30, 3.84 once both halves land) | api `kpi/**` (request-stream consumer, queries, buckets, Artificial Analysis fetch and id map, 90-day purge), `routes/kpi.py`; `tests/integration/test_kpi_*.py` |
| WP-websec | 2 | 10.1-10.82 except WP-gateway, WP-theme and WP-desktop ids; extras 3.57, 5.5, 5.7-5.11, 5.15, 5.60, 5.61, 5.68-5.73, 5.75 | api `app.py`, `errors.py`, `auth.py`, `security/**` (sessions, OIDC, CSRF, bearer check, 426 check, rate limits, headers middleware, log scrubbing, operator alerts), `routes/__init__.py`, `routes/common.py`, `routes/public.py`, `routes/web_auth.py`, `routes/internal_authz.py`, `routes/web/__init__.py`, `routes/web/me.py`, `routes/app/__init__.py`, `routes/app/session.py`; `docs/deploy/examples/_shared/caddy/**`, `docs/deploy/examples/*/modules/edge-*/**`; `tests/integration/test_websec_*.py` |
| WP-desktop | 2 | 12.1-12.75; extras 10.30, 10.31, 10.68 | `client/**` |
| WP-release | 3 | 13.1-13.52, 14.1-14.2; extras 3.9, 3.10, 3.58, 3.59, 3.69, 3.93 | api `__init__.py`, `settings.py`, `openapi.py`, `db/__init__.py`, `db/migrate.py`, `routes/releases.py`; `docs/deploy/examples/**`, `ops/deploy/**`, `ops/deploy.sh` (except spikes), `ops/api/**`, `ops/backup/**`, `ops/postgres/**`, `ops/dev-env.sh`, `ops/test-stack.sh`, `ops/upgrade.sh`/`ops/install.sh` (stubs), `ops/restore-check.sh`; `.github/**`; `tests/release/**`; `README.md`, `docs/deploy.md`, this file |

All api paths are under `server/api/src/keyconnect_api/`. Tests live beside their code
(`server/*/tests/unit/test_<area>_*.py`) and in `tests/integration/test_<wp>_*.py`.

## 3. Shared files and contract changes

| File | Owner | How others change it |
|---|---|---|
| `server/api/src/keyconnect_api/db/models.py` | per section (section comment names the WP) | Edit only your section, always with a new revision `db/migrations/versions/<NNNN>_<wp>_<slug>.py`, expand only (new tables, nullable columns, new indexes). Linear history: rebase onto the current head and re-point `down_revision`; never a merge revision. Contract (drop) only one release after nothing reads the column. |
| `db/migrations/versions/0001_initial_schema.py` | WP-release | Frozen. Never edit a released revision. |
| `server/plugin/src/keyconnect_plugin/ledger/keys.py`, `events.py` | WP-gateway | Additive changes (new key, new field with a default, new event type) by the needing WP in its own commit with the contract test updated; renames, type or TTL changes need the parent's approval. New stream fields keep `VERSION`; a breaking change bumps it. |
| `server/api/openapi.json` | generated | Any WP that changes a route regenerates it in the same commit (`uv run python -m keyconnect_api.openapi`); on a merge conflict regenerate. A breaking change under `/api/app/*` needs WP-desktop's sign-off. |
| `settings.py` | WP-release | Append a field in your WP's block plus a row in section 4.5 (test-enforced). |
| `pyproject.toml` (root and `server/*`), `uv.lock` | WP-release | Add the dependency to your package's `pyproject.toml`, run `uv lock && uv sync --all-packages --all-groups`; on a lock conflict take either side and re-run `uv lock`. |
| `docs/deploy/examples/_shared/modules/`, `docs/deploy/examples/test/`, `ops/dev-env.sh` | WP-release | Append-only: new environment lines, new secrets in `dev-env.sh`, new services or volumes for your WP. Never change another WP's lines. Built images are tagged `keyconnect/<svc>:${KC_IMAGE_TAG:-dev}` (also every service reusing one: migrate, model-map-init, fake-provider, litellm-b, api-b, test overlays); `ops/test-stack.sh env N` exports `KC_IMAGE_TAG=sN`, so one slot's `--build` never replaces another slot's images. Tests and overlays name images by that tag (`kcstack.IMAGE_TAG`), never a literal `:dev`. |
| `docs/deploy/examples/_shared/caddy/keyconnect.caddy` (+ the edge modules' Caddyfile, nginx and Traefik configs) | WP-websec | Ask WP-websec; WP-gateway's `/v1` matchers already exist. |
| `ops/keycloak/Dockerfile` | WP-sync | Reserved lines for WP-theme: `COPY ops/keycloak/theme/keyconnect /opt/keycloak/themes/keyconnect` before `kc.sh build`. |
| `ops/postgres/init-databases.sh` | WP-release | WP-kpi (spend read-only role) and WP-websec (audit purge role) send the SQL to WP-release. |
| `tests/integration/kcfixtures.py`, `kcstack.py`, `conftest.py` | WP-gateway | Append fixtures; never change an existing fixture's behaviour. |
| `.github/workflows/ci.yml` | WP-release | Fast tests only (no stack): append steps for your area. Stack tests run in `release.yml` job `integration`. |
| `openspec/changes/archive/2026-11-20-build-keyconnect-gateway/tasks.md` | each WP for its own ids | Tick only your ids. |
| `server/api/src/keyconnect_api/services.py` | shared hook (WP-sync wrote it) | Background services started by the app lifespan: append one `register(name, start, stop)` line in `_register_all()`; skipped without `KEYCONNECT_DATABASE_URL`. |

Cross-WP functions frozen now (owner implements first, others call them; until then callers mock them):

- `keyconnect_api.audit.record(session, *, actor, action, source, object_type=None, object_id=None,
  group_id=None, before=None, after=None) -> None` (WP-sync): one `audit_events` row.
- `keyconnect_api.sharing.notify.emit(session, user_id, type: AppEventType, payload: dict, dedupe_key=None)
  -> int | None` (WP-sharing): inserts into `app_events` (no-op on a used `dedupe_key`), publishes
  `Channel.APP_EVENTS` after commit.
- `keyconnect_api.sharing.end_ties(session, user_id, reason) -> None` (WP-sharing): ends gifts given and
  received, closes asks, clears queue and pins (identity group change).
- `keyconnect_api.accounts.refresh.request_refresh(account_id: uuid.UUID, reason: str) -> None` (WP-accounts):
  background refresh (called by the signal-stream consumer).
- `keyconnect_api.accounts.credentials.credential_for(account_id: uuid.UUID) -> Credential | None` (WP-accounts):
  async; the decrypted current credential `Credential(api_base, headers, api_key, custom_llm_provider)` of one
  account for keyconnect-api's own provider calls (count_tokens forwarding). No refresh in the call; None when
  the account is not active, the access token has expired, or the provider is Copilot (token only in the deployment).
- `keyconnect_api.identity.store.resolve(user_id) -> Principal fields` (WP-sync): group and role for `auth.py`.

## 4. Contracts

### 4.1 Postgres (`keyconnect` database)

Models: [`db/models.py`](../server/api/src/keyconnect_api/db/models.py); initial revision:
[`db/migrations/versions/0001_initial_schema.py`](../server/api/src/keyconnect_api/db/migrations/versions/0001_initial_schema.py).
`python -m keyconnect_api.jobs migrate` runs `alembic upgrade head` (psycopg) against
`KEYCONNECT_DATABASE_URL`; the app uses asyncpg (`db.async_url`). Constraint names follow the naming
convention in `models.py`, so later revisions can address them.

| Area (owner) | Tables |
|---|---|
| Identity mirror (WP-sync) | `groups` (Keycloak id), `users` (Keycloak subject, `group_state`, admin grant time, notification switches), `memberships`, `group_sharing_rules` (last valid `keyconnect.sharing`), `api_keys` (hash + prefix only), `litellm_write_log` |
| Accounts (WP-accounts) | `provider_definitions` (id + version, JSON), `accounts` (one deployment each, plan, status, desired-state flags `admin_disabled`/`admin_removed`, allow-list, budget, fee, sharing settings), `account_credentials` (AES-GCM blob, expiries, refresh failure state), `pending_refresh`, `pending_logins`, `quota_snapshots` |
| Sharing (WP-sharing) | `asks` (one open per asker and account), `gifts`, `queue_items`, `app_events` (SSE outbox, 14 days, `dedupe_key`) |
| Gateway (WP-gateway) | `cooldowns`, `catalog_versions`, `served_maps` (`kc_map_version`), `catalog_events` |
| KPI (WP-kpi) | `request_events` (90 days, group at request time), `model_insight`, `model_insight_map` |
| Web security (WP-websec) | `web_sessions` (web and gate, id hash, encrypted tokens), `devices`, `gate_access_log`, `audit_events` (append-only trigger: UPDATE, TRUNCATE and DELETE of rows younger than 1 year fail), `operator_alerts` |
| Release (WP-release) | `settings` (`schema.release` for the rollback guard, job cursors) |

Secrets: provider tokens, PKCE verifiers, device codes and OIDC tokens are AES-256-GCM blobs
(`nonce || ciphertext || tag`) with a `key_id` naming the key in `KEYCONNECT_ENCRYPTION_KEY` /
`KEYCONNECT_ENCRYPTION_KEYS_OLD`; API keys only as LiteLLM's hashed token plus a display prefix.

### 4.2 redis-kc ledger

[`ledger/keys.py`](../server/plugin/src/keyconnect_plugin/ledger/keys.py) lists every key: pattern, type,
TTL, writer, readers, durable or ephemeral. Groups: membership and rules (durable, written by
keyconnect-api, `kc:mirror:version` bumps on each write, `kc:mirror:ready` gates replica readiness), usage
(windows, tokens per percent, attribution, pace, rolling spend, cost history), in-flight state
(reservations, pins, active sets, in-flight counts, cooldowns, refresh-ask throttle), streams, and
keyconnect-api private keys (`kc:api:*`: session refresh lock, login transactions, rate limits, duplicate
attempts, job locks). Atomic Lua ops are named in `keys.OPS` with KEYS and ARGV order; WP-gateway writes
them as `ledger/lua/<op>.lua`. Connection setup: [`ledger/client.py`](../server/plugin/src/keyconnect_plugin/ledger/client.py)
(`KEYCONNECT_REDIS_URL`, 500 ms command timeout = "redis-kc unavailable", degraded mode).

### 4.3 Event streams, channels and app events

[`events.py`](../server/plugin/src/keyconnect_plugin/events.py):

- Stream `kc:stream:requests`, consumer group `keyconnect-api`: one `RequestEvent` (flat string fields,
  `v=1`) per request; trimmed by `MINID` to 24 h; drops counted in `kc:stream:requests:dropped`.
- Stream `kc:stream:signals`, same group: `Signal` (`cooldown` persisted to `cooldowns`, `refresh` handed
  to `accounts.refresh.request_refresh`, `empty_output` counted).
- Pub/sub: `kc:chan:keycache` (bust the 15 s `/key/info` cache), `kc:chan:membership`, `kc:chan:mapversion`,
  `kc:chan:appevents` (wake SSE streams), `kc:chan:sessions` (close streams on revoke, group move, role).
- SSE on `/api/app/events`: `AppEventType` names (`ask.received`, `gift.ended`, `login.needed`, `resync`, ...),
  `id:` = `app_events.id`, heartbeat comment every 30 s, 14-day catch-up.

### 4.4 HTTP surface (keyconnect-api)

Routers: [`routes/`](../server/api/src/keyconnect_api/routes/), mounted by `create_app()` before the static web
client; contract exported to [`server/api/openapi.json`](../server/api/openapi.json) (`uv run python -m
keyconnect_api.openapi`, test-enforced). Route classes, each path exactly one:

| Class | Paths | Credential (dependency) |
|---|---|---|
| public | `/healthz`, `/api/public/config`, `/updates/latest.json`, `/updates/{version}/{file}`, static assets | none |
| OIDC login | `/api/web/auth/*` (incl. `gate/*` on the admin hosts) | `__Host-kc-login` transaction cookie |
| browser | `/api/web/*` (`me`, `devices`, `access`, `keys`, `accounts`, `downloads`, `kpi/*`, `group/*` (group admins), `invites/*`, `invite-links/*` (the link lookup and hold are anonymous)) | `auth.WebUser` + `auth.web_csrf` on changes |
| desktop | `/api/app/*` (`me`, `device`, `signout`, `events`, `providers`, `accounts`, `logins`, `gifts`, `queue`, `group/accounts`, `asks`) | `auth.AppUser` (bearer, `azp`, 426) |
| model | `GET /v1/models`, `GET /v1/models/{id}`, `POST /v1/messages/count_tokens` | `keyauth.ApiKeyUser` |
| logout token | `POST /api/keycloak/backchannel-logout` | realm-signed logout token |
| internal | `/internal/authz`, `/internal/model-cost-map.json` | compose network only (Caddy 404) |
| downloads | `/downloads/{version}/{file}` | signed URL + session |

Every handler is a 501 stub until its WP fills it. Errors use
[`errors.py`](../server/api/src/keyconnect_api/errors.py): `{"error": {"type": "keyconnect_<code>", "message",
"code"}}` (Anthropic shape with `anthropic-version`), header `x-keyconnect-origin: gateway`, codes in
`errors.Code`. Request bodies refuse unknown fields (`routes.common.StrictBody`). Handlers take the caller
only from the dependencies in [`auth.py`](../server/api/src/keyconnect_api/auth.py) (`Principal`: user, group
and role from the membership store, `require_group()` for group-scoped routes).

### 4.5 Settings

[`settings.py`](../server/api/src/keyconnect_api/settings.py): `load(env)`; secrets have no default and
fail at use (`Settings.require`). keyconnect-api reads:

| Variable | Default | Purpose |
|---|---|---|
| `KEYCONNECT_DOMAIN` | `keyconnect.example.com` | Main host when `KEYCONNECT_PUBLIC_URL` is unset |
| `KEYCONNECT_PUBLIC_URL` | derived | Public URL (scheme, host, port) of the main host; issuer, cookies, links, admin origins. Unset: from domain + deprecated `KEYCONNECT_HTTP_PORT`/`KEYCONNECT_HTTPS_PORT` |
| `KEYCONNECT_LITELLM_ADMIN_HOST` | `gateway.<host>` | LiteLLM admin hostname |
| `KEYCONNECT_FIRST_ADMIN_EMAIL` | empty | While no active realm admin exists, the first verified sign-in with this email becomes realm admin |
| `KEYCONNECT_ADMIN_CHECK_DAYS` | 30 | Realm admins confirm a second check (passkey or authenticator code) on the LiteLLM admin host at most once per this many days (1..90); KeyConnect records each admin's last one |
| `KEYCONNECT_KC_ADMIN_HOST` | `kcadmin.<host>` | Keycloak admin hostname |
| `KEYCONNECT_HTTP_PORT` | unset | Dev only: plain HTTP port |
| `KEYCONNECT_HTTPS_PORT` | 443 | Public HTTPS port; not 443 only for local staging (`ops/staging.sh`) |
| `KEYCONNECT_VERSION` | `dev` | Release version (installers, updates) |
| `KEYCONNECT_MIN_APP_VERSION` | `0.0.0` | Desktop apps below it get 426 |
| `KEYCONNECT_WEB_DIST` | `/web` | Built web client |
| `KEYCONNECT_DOWNLOADS_DIR` | `/downloads` | Installers and update files volume |
| `KEYCONNECT_CONFIG_FILE` | `/etc/keyconnect/config.yaml` | Git-managed config: realm default sharing rules, `catalog.acceptNext` |
| `KEYCONNECT_DEFAULT_SEED_FILE` | `/usr/share/keyconnect/seed.yaml` | Settings of a new server without its own `seed.yaml` (which lies next to `KEYCONNECT_CONFIG_FILE`) |
| `KEYCONNECT_CHAT_FAMILIES_FILE` | `/usr/share/keyconnect/chat-completions-families.json` | JSON list of the conformance families on the chat completions fallback (`/api/web/access`, `/v1/models` `recommended_api`); baked into the image. Keep it outside a config directory mounted over `/etc/keyconnect` (the old path is used with a warning if only it exists) |
| `KEYCONNECT_DATABASE_URL` | secret | `postgresql://` URL of the keyconnect database |
| `KEYCONNECT_REDIS_URL` | required | redis-kc URL (no default; start fails without it) |
| `KEYCONNECT_TEST_CLOCK` | `false` | Tests only: test clock |
| `KEYCONNECT_PROMPT_CACHE` | on | LiteLLM: `off` turns prompt caching off ([deploy](deploy.md#prompt-caching); old name `KEYCONNECT_ANTHROPIC_PROMPT_CACHE` still read) |
| `KEYCONNECT_TEST_PROMPT_CACHE_HOSTS` | empty | Tests only (LiteLLM, needs `KEYCONNECT_TEST_CLOCK`): hosts treated as Anthropic's and Copilot's for prompt caching (the test example: `fake-anthropic`, an alias of the fake provider) |
| `LITELLM_URL` | required | LiteLLM management API (no default) |
| `LITELLM_REPLICAS_HOST` | required | DNS name resolving to every LiteLLM replica (no default) |
| `LITELLM_MASTER_KEY` | secret | LiteLLM master key (litellm and keyconnect-api only) |
| `LITELLM_SPEND_DATABASE_URL` | secret | Read-only role on LiteLLM spend tables |
| `KEYCONNECT_MODEL_MAP_DIR` | `/model-map` | Base cost map volume keyed by LiteLLM digest |
| `KEYCLOAK_INTERNAL_URL` | required | Keycloak internal URL incl. `/auth` (no default) |
| `KEYCLOAK_REALM` | `keyconnect` | Realm |
| `KEYCLOAK_WEB_CLIENT_ID` | `kc-web` | BFF client |
| `KEYCLOAK_WEB_CLIENT_SECRET` | secret | |
| `KEYCLOAK_DESKTOP_CLIENT_ID` | `kc-desktop` | Desktop public client |
| `KEYCLOAK_GATE_CLIENT_ID` | `kc-gate` | Admin gate client |
| `KEYCLOAK_GATE_CLIENT_SECRET` | secret | |
| `KEYCLOAK_SESSIONS_CLIENT_ID` | `kc-sessions` | Service account: deletes revoked desktop offline sessions, manages people, reads failed admin sign-ins (`view-events` realm-management role) for the operator alert, evaluated every `KEYCONNECT_ALERT_INTERVAL_S` (WP-websec) |
| `KEYCLOAK_SESSIONS_CLIENT_SECRET` | secret | |
| `KC_PLUGIN_AUTH_KEY` | secret | Derived plugin claim key, `urlsafe_b64(HMAC-SHA256(LITELLM_SALT_KEY, "keyconnect"))`; keyconnect-api never gets the salt key |
| `KEYCONNECT_SESSION_SECRET` | secret | Session id and CSRF HMAC |
| `KEYCONNECT_DOWNLOAD_URL_SECRET` | secret | Signed installer URLs |
| `KEYCONNECT_HSTS_PRELOAD` | `false` | HSTS preload (operator choice) |
| `KEYCONNECT_EDGE_PEERS` | empty | Hostnames or CIDRs of the KeyConnect edge; `X-Forwarded-For` read only from it or a trusted proxy |
| `KEYCONNECT_TRUSTED_PROXIES` | empty | CIDRs of the operator's front proxies; client IP = right-most chain address that is neither |
| `KEYCONNECT_RATELIMIT_SIGNIN_PER_MIN` | `10` | Per IP |
| `KEYCONNECT_RATELIMIT_API_PER_MIN` | `120` | Per user |
| `KEYCONNECT_RATELIMIT_KEYS_PER_HOUR` | `10` | Per user |
| `KEYCONNECT_RATELIMIT_PLUGIN_WRITES_PER_MIN` | `60` | KeyConnect plugin writes per realm admin |
| `KEYCONNECT_RATELIMIT_KEY_PER_MIN` | `120` | Per API key: `/v1/models*` + count_tokens |
| `KEYCONNECT_RATELIMIT_KEY_IP_PER_MIN` | `1200` | Per IP: `/v1/models*` + count_tokens |
| `KEYCONNECT_RATELIMIT_KEY_FAIL_PER_MIN` | `30` | Per IP: unknown API keys looked up |
| `KEYCONNECT_RATELIMIT_LOGINS_PER_10MIN` | `10000` | All IPs: sign-in starts (bounds login records in redis-kc) |
| `KEYCONNECT_RATELIMIT_GROUP_INVITES_PER_HOUR` | `20` | Per group admin: new users, invites and invite links |
| `KEYCONNECT_RATELIMIT_GROUP_WRITES_PER_HOUR` | `60` | Per group admin: other group-admin writes |
| `KEYCONNECT_RATELIMIT_JOIN_PER_MIN` | `30` | Join page link lookups and accepts, per client IP and per user |
| `KEYCLOAK_SMTP_HOST` | empty | The install's one mail server, used by Keycloak (sign-up, password mails) and KeyConnect (security notices); empty = KeyConnect sends no mail |
| `KEYCLOAK_SMTP_PORT` | `587` | SMTP port |
| `KEYCLOAK_SMTP_FROM` | empty | Sender address; empty = KeyConnect sends no mail |
| `KEYCLOAK_SMTP_AUTH` | `false` | SMTP authentication with user and password |
| `KEYCLOAK_SMTP_USER` | empty | SMTP user |
| `KEYCLOAK_SMTP_PASSWORD` | secret | SMTP password (same secret as Keycloak's) |
| `KEYCLOAK_SMTP_STARTTLS` | `true` | STARTTLS |
| `KEYCLOAK_SMTP_SSL` | `false` | Implicit TLS (SMTPS) instead of STARTTLS |
| `KEYCONNECT_ENCRYPTION_KEY` | secret | `<key_id>:<base64 32 bytes>` AES-256-GCM |
| `KEYCONNECT_ENCRYPTION_KEYS_OLD` | secret | Retired keys, decrypt only |
| `KEYCONNECT_TEST_OUTBOUND_PRIVATE_HOSTS` | empty | Tests only (needs `KEYCONNECT_TEST_CLOCK`): provider hosts (fake OAuth) allowed on private addresses |
| `ARTIFICIAL_ANALYSIS_API_KEY` | secret | Model insight |
| `KEYCONNECT_ALERT_WEBHOOK_URL` | secret | Operator alerts |
| `KEYCONNECT_ALERT_INTERVAL_S` | `60` | Operator alert evaluation and send interval (WP-websec) |

The `litellm` service additionally gets `KEYCONNECT_REDIS_URL` (plugin ledger),
`LITELLM_MODEL_COST_MAP_URL=http://keyconnect-api:8000/internal/model-cost-map.json` and, in tests,
`KEYCONNECT_TEST_CLOCK=1`. Wiring them into compose is
WP-gateway's and WP-sync's (append-only rule).

## 5. LiteLLM internal touchpoints

Public extension points (D1): `CustomLogger` hooks from `litellm_settings.callbacks`, management endpoints,
`LITELLM_MODEL_COST_MAP_URL`, `/reload/model_cost_map`. LiteLLM is updated by hand while preparing a release: the newest
`main-stable` digest in `ops/litellm/Dockerfile` and the same version in `server/plugin/pyproject.toml`
(`docs/deploy.md`, releases). Everything below is internal, pinned to LiteLLM
1.116.0 and covered by the kept spike tests on every bump (fail closed: 503 `keyconnect_routing_unavailable`):

| Touchpoint | Source (1.116.0) | Why | Kept test |
|---|---|---|---|
| `Router.set_custom_routing_strategy` on `proxy_server.llm_router`; the install check reads `router._core._custom_strategy` (`hooks.py`) | `router_deprecated.py:781`, `router_rust/core.py:2215` (`_custom_strategy`) | install the strategy (no config key) | `tests/spikes/router/test_2_1_custom_strategy.py` |
| `_core_async_get_available_deployment` identity check, per request | `router_rust/core.py:1759` | a `router_settings.routing_strategy` write removes the strategy in place (2.3) | `test_2_3_router_rebuild.py::test_router_settings_change_resets_strategy_without_replacing_router` |
| callback module imported by `ProxyConfig.load_config` inside the lifespan (`proxy_startup_event`), i.e. in the proxy's running event loop | `proxy_server.py:1511-1609`, `types_utils/utils.py:15` (`get_instance_fn`) | `KeyConnectHandler.start()` at import starts the ledger copy loop and the readiness listener (3.95); outside a running loop it starts nothing | L2 `tests/integration/test_gateway_readiness.py` (probe 200 at all), L1 `test_readiness.py` |
| `llm_router is None` until the first deployment | `proxy_server.py:7926-7952` | startup self-check counts it as "not serving yet" (2.1) | `test_2_1_custom_strategy.py` |
| `metadata.previous_models[*].deployment_id` (`litellm_metadata` or `metadata`) | `router_python_core.py:10318-10360` | exclude failed accounts on retry (2.2) | `test_2_2_retry.py::test_retry_reinvokes_strategy_and_exposes_failed_deployment` |
| `request_kwargs["_retry_skipped_deployment_ids"]` and `should_retry` statuses | `router_python_core.py:9481-9495`, `utils.py:8246` | same (2.2) | `test_2_2_retry.py::test_litellm_skip_list_by_status` |
| `/model/update` pop + re-add of one deployment; config-change pub/sub propagation | `router_python_core.py:11991-12045`, `config_sync_pubsub.py` | token refresh, `coordination_redis` set explicitly (2.3) | `test_2_3_router_rebuild.py::test_model_management_calls_keep_router_and_strategy` |
| Exception attributes `failed_deployment_id`, `litellm_response_headers` | router and exception mapping | failure origin rule (2.9) | `tests/spikes/protocol` (2.9) |
| Thinking guard, three guards in `thinking_guard.py` (`_keep_thinking`, `_placed`, `_unknown_place`): keep thinking LiteLLM now drops, place it, and refuse an unknown placement | `llms/base_llm/anthropic_messages/transformation.py:205` and the streaming iterator it wraps | keep the thinking signature across turns | `server/plugin/tests/unit/test_thinking_guard.py` |
| `BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error` (patched at hooks import, `thinking_guard.py`) | `llms/base_llm/anthropic_messages/transformation.py:192` | no stripped-thinking resend on "Invalid signature in thinking" (D2) | `server/plugin/tests/unit/test_thinking_guard.py`, `tests/conformance/test_passthrough.py` (4.10) |
| `log_post_api_call` `kwargs["original_response"]`: the raw answer text, or the Anthropic stream parser (`ModelResponseIterator`, before iteration) | `llms/anthropic/chat/handler.py:253`, `chat/transformation.py:3237`, `vertex_ai/gemini/...gemini.py:3017` | raw provider blocks for "Output items never omitted" on chat-translated providers (Anthropic, Gemini Code Assist) | `server/plugin/tests/unit/test_touchpoints.py::test_raw_anthropic_data_reaches_log_post_api_call`, `test_gemini_code_assist.py::test_raw_events_reach_log_post_api_call` |
| Anthropic `ModelResponseIterator.chunk_parser(chunk=<raw event dict>)` called through the instance once per raw SSE event (the plugin wraps it per request) | `llms/anthropic/chat/handler.py:1448` | same | same |
| `CustomLLM.astreaming` called (not awaited) inside `litellm.acompletion`'s executor thread, its iterator wrapped at once in `CustomStreamWrapper`; only the chat router reads the first chunk early | `main.py:922` (`run_in_executor`), `main.py:5346-5373`, `router_python_core.py:5049-5057` | Code Assist opens its stream on the proxy loop (`bind_loop` at `start()`) before the call returns, so a 429/5xx before the first chunk fails over over `/v1/responses` too (GEM-5) | `test_gemini_code_assist_wire.py::test_429_before_the_first_chunk_fails_over` |
| `VertexGeminiConfig.translate_developer_role_to_system_role` (LiteLLM's Gemini dialect conversion, skipped on the custom-provider path) | `llms/base_llm/chat/transformation.py:200`, `main.py:6023` | Code Assist runs it before LiteLLM's Gemini body transform: pi's `developer` message becomes the system instruction (GEM-1) | `test_gemini_code_assist_wire.py::test_developer_message_is_the_system_instruction`, `test_touchpoints.py` |
| `/v1/messages` adapter: thinking block `index` opens a new thinking block and releases the held signature | `llms/anthropic/messages/adapters/streaming_iterator.py:187-220, 515-536, 1559-1566` | each signed Gemini thought part stays its own signed thinking block (GEM-2) | `test_gemini_code_assist_wire.py::test_each_thought_part_is_its_own_signed_thinking_block` |
| `LiteLLMAnthropicMessagesAdapter.translate_streaming_openai_chunk_to_anthropic_content_block` (and its `_`-prefixed alias), patched at hooks import (`signature_guard.py`) | `llms/anthropic/messages/adapters/transformation.py:1718-1777` | a thinking block opened by a signed chunk got the signature in `content_block_start` and again in `signature_delta` (client kept it doubled); the start now carries signature "" (GEM-6, D2) | `test_gemini_code_assist_wire.py::test_signed_empty_thought_reaches_messages_clients_with_its_signature_once`, `test_thinking_guard.py`, `test_touchpoints.py` |
| Gemini body: one unsigned thought part from `reasoning_content`, placeholder `thoughtSignature` base64(`skip_thought_signature_validator`) on unsigned function calls | `llms/vertex_ai/gemini/transformation.py:870-872`, `litellm_core_utils/prompt_templates/factory.py:1344` | Code Assist rebuilds one thought part per replayed thinking block with its own signature and removes the placeholder (no fabricated signature, GEM-3) | `test_gemini_code_assist_wire.py::test_replayed_signatures_go_back_on_their_thought_parts_over_messages` (and `_over_responses`) |
| `_hidden_params["additional_headers"]` (`llm_provider-*`) on the answer, else on the Router's `FallbackResponsesStreamWrapper._billing_source`, else on the streamed Responses bridge's `litellm_custom_stream_wrapper`, else `litellm_logging_obj.model_call_details["response_headers"]` (raw, set per attempt by the Messages handler; only with `custom_llm_provider == "anthropic"`) | `types/utils.py:2264`, `router_python_core.py:4378`, `responses/litellm_completion_transformation/streaming_iterator.py:164`, `llms/custom_httpx/llm_http_handler.py:2737` | Anthropic `anthropic-ratelimit-unified-*` headers to the client (`ratelimit_headers.py`) | `server/plugin/tests/unit/test_ratelimit_headers_wire.py` |
| `litellm_session_id` in the request data, its marks `litellm_session_id_generated` and `litellm_caller_session_id` | `litellm_core_utils/provider_affinity.py`, `constants.py:1698-1700` | One conversation id for KeyConnect's pins and LiteLLM: `convkey` settles it, the pre-call hook sets it, LiteLLM's provider handlers send it (OpenCode, Fireworks, ChatGPT). KeyConnect keeps no list of providers for it | `test_prompt_cache_wire.py`, `test_conversation_id.py`, `tests/conformance/test_provider_sweep.py` |
| `decrypted_response_id`, `ResponsesAPIRequestUtils.decode_previous_response_id_to_original_previous_response_id` | `proxy/hooks/responses_id_security.py:350`, `responses/utils.py:809` | `previous_response_id` back to the provider's id under which the answer was recorded | `test_touchpoints.py`, `tests/conformance/test_conversation_id.py` |

Reconcile alerts on any `router_settings.routing_strategy` and any `api_base` change (2.3, 2.13).

## 6. Decisions taken in wave 0 (spec gaps)

- **Update manifest path:** `GET /updates/latest.json` (Tauri static manifest, built at runtime). Specs name
  no path.
- **Gate login path:** `/api/web/auth/gate/login|callback`, served on the admin hosts before `forward_auth`
  (OIDC login class). Specs only name the `kc-gate` client.
- **KPI paths:** `/api/web/kpi/{overview,cost,performance,reliability,accounts,people,model-insight}`. The
  test plan's `/api/web/usage?account=` probe then gets 404, which its expected outcome allows.
- **Sharing settings** are `PUT /api/app/accounts/{id}/sharing` (desktop only, share-requests), owned by
  WP-sharing although the columns live on `accounts`.
- **Signal stream:** cooldown persistence and refresh requests travel on a second stream
  (`kc:stream:signals`), since the plugin cannot write Postgres.
- **KPI `range` and `scope`** are validated in the handler (400 / 403 as specified), not by FastAPI (422).
- **Quota snapshots** are also kept in Postgres (`quota_snapshots`) so the Accounts tab and rehydrate need
  no provider call; the gate still reads only redis-kc.
- **Task 3.5** is split: producer WP-gateway (wave 1), consumer WP-kpi (wave 2).
- **SSRF guard** (part of 10.3) moves to WP-gateway, its first user (catalog, wave 1).
