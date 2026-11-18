# WP-release build log

## Run 1 — state at hand-off

### Ticked (20)
13.5, 13.16, 13.17, 13.21, 13.22, 13.24, 13.31, 13.36, 13.37, 13.38, 13.39, 13.40, 13.41, 13.45, 13.49, 13.50,
13.52, 3.9, 3.10, 3.69.

### Built
- **Production stack** = `ops/compose.yaml` + `ops/compose.prod.yaml` (overlay: released images
  `${KEYCONNECT_REGISTRY:-ghcr.io/keyconnect}/keyconnect-<svc>:${KEYCONNECT_VERSION}`, `build: !reset`, proxy
  `KEYCONNECT_SCHEME=https` + `KEYCONNECT_HTTP_PORT=443` on 80/443(+udp) with `caddy-data`, https Keycloak/LiteLLM
  URLs incl. `KC_HOSTNAME_ADMIN`, health checks 10 s × 3, `BACKUP_PATH` bind, config dir mount, `installers-init`
  = `rm -rf` + `cp -a /installers/.` from `keyconnect-installers`). `ops/.env.example` sets
  `COMPOSE_FILE=compose.yaml:compose.prod.yaml`, so `docker compose up -d` in `ops/` is the production stack.
- **Caddy TLS** (parent-approved edit in WP-websec's Caddyfile, commit a6590c0): site scheme
  `{$KEYCONNECT_SCHEME:http}`, `auto_https off` removed (dev stays http-only because every address is `http://`).
- Dev compose additions: api env `KEYCONNECT_VERSION`, `KEYCONNECT_MIN_APP_VERSION`, `KEYCONNECT_DOWNLOAD_URL_SECRET`,
  `KEYCONNECT_ALERT_WEBHOOK_URL`, `downloads:/downloads:ro`; Keycloak `KC_HOSTNAME_ADMIN`; backup `BACKUP_AT`,
  `KEYCONNECT_ALERT_WEBHOOK_URL`; `dev-env.sh` adds `KEYCONNECT_DOWNLOAD_URL_SECRET`; init creates
  `keyconnect_audit_purge` (NOLOGIN; restored dumps GRANT to it). Opt-in `api-b` replica (profile `api-replica`,
  `KC_EXTRA_PROFILE=api-replica ops/test-stack.sh N up -d --wait api-b`, port `KC_PORT_API_B` = 18001+10N) for
  WP-gateway 3.76.
- **Backups** (`ops/backup/backup.sh`): sets written as `.part` then renamed; `prune` = 14 newest + first set of each
  of the 8 newest earlier ISO weeks (awk, busybox + BSD); Postgres unreachable -> `direct_alert` POSTs the
  `backup_failure` JSON to `KEYCONNECT_ALERT_WEBHOOK_URL` (wget, 1+3 tries).
- **Operator scripts**: `ops/upgrade.sh` (cosign verify 5 images keyless or `KEYCONNECT_COSIGN_KEY`, `backup.sh now`,
  pull, `up -d --wait`; stops before pull), `ops/restore-check.sh` (+ `compose.restore-check.yaml`, internal network,
  no proxy/backup; PASS verified on slot 2 in ~80 s).
- **Rollback guard** (`db/migrate.py`): `settings` `schema.release` = newest semver that migrated; unknown newer
  Alembic revision left as is; > 1 minor (or major) back -> `RollbackRefused` in `migrate` and at api start
  (`rollback-guard` registered FIRST in `services.py`, shared hook). `dev` never checks/records.
- **Releases routes** (`routes/releases.py`): see server/api/AGENTS.md row. `Downloads.sha256sums_url` added
  (WP-web request); file naming `KeyConnect_<v>_<universal|x64|arm64>.<fmt>` set by `collect-bundle.sh`.
- **CI**: `.github/workflows/release.yml` (prepare/enterprise scan, osv audit gate, desktop on 5 native runners with
  `--config` version/updater pubkey from `vars.TAURI_UPDATER_PUBKEY`, `scan-binary.sh`, sign-set (GPG, SHA256SUMS,
  `check_release_set.py`) BEFORE images push (hash check before push, cosign keyless), publish (installers image,
  cosign, `release-notes.sh`, gh release)); `restore-drill.yml` (monthly, issue on failure); `.github/renovate.json`;
  `conformance-live.yml` `--reruns 2` via `uv run --with pytest-rerunfailures`; ci.yml jobs `release`
  (tests/release + actionlint) and a hash-check step in `stack`. actionlint 1.7.7 clean (`.github/actionlint.yaml`
  knows `windows-11-arm`).
- Docs: `README.md`, `docs/deploy.md`; architecture.md section 5 thinking-guard row (WP-gateway request).

### Tests
- L1: `server/api/tests/unit/test_release_{backup,routes,rollback}.py` (12). CI-class: `tests/release/` (25, the hash
  test needs local litellm images, ~2.5 min). L2: `tests/integration/test_release_{downloads,backup,rollback,stack}.py`
  (12, all green on slot 2). Full `uv run pytest server -q`: 850 passed.

### Next (in order)
1. Tick by evidence where other WPs' L2 tests already cover the scenario (check each, then tick): 13.7-13.10
   (`test_websec_caddy.py`), 13.11/13.12/13.20/13.27 (`test_websec_gate.py`, `test_websec_outage.py`), 13.13/13.25
   (`test_websec_litellm_sso.py` seat cap), 13.14/13.15 (realm export, published ports), 13.19/13.30
   (`test_gateway_catalog.py` 3.42/3.43), 13.23 (`test_websec_bff.py` app-version), 13.28 (`test_websec_masterkey.py`),
   13.47/13.48 (`test_websec_logs.py`, Caddy log filter).
2. 13.34 / 13.44 L2 for `ops/upgrade.sh`: local `registry:2` + cosign key pair (`KEYCONNECT_COSIGN_KEY`), push
   retagged dev images as 0.9.0/0.9.1, run upgrade.sh against a prod-overlay stack; then tick 13.3.
3. 13.26 (`docker pause` -> unhealthy within 30 s on the prod overlay), 13.29 (migrate exit 1 / delayed 120 s), 13.6
   (Keycloak image check without the jar: build fails at COPY; listener enabled), 13.18 (CI job: previous release
   api image on the new schema + smoke suite), 13.46 (canary secrets scan of built images in release.yml), 3.59.
4. 13.1/13.2/13.4/14.1 need a staging host and a GitHub remote (tag build); 13.32/13.33/13.35/13.42/13.43, 3.58/3.93
   are GitHub-side (branch protection: required checks `ci / stack`, `conformance-live / live`; a skipped required
   check blocks merge) — document in deploy/CONTRIBUTING and tick only once observed. 14.2 security review.

### Decisions
- Production = overlay on the dev compose file (not a copy): other WPs keep appending env lines in one place.
- Retention: 14 daily + up to 8 weekly *in addition* (weeklies are week-firsts not already daily) -> 22 sets.
- Health checks in prod via `nc -z 127.0.0.1 443` for Caddy (80 redirects; no SNI for 127.0.0.1).
- `restore-check.sh` throwaway has no egress (restored tokens must never refresh against providers).
- `/downloads` refusals: bad signature or expiry 403, no session 401; only update files, `SHA256SUMS` and the GPG key
  are public under `/updates`.
- Audit purge role: created in `init-databases.sh` (NOLOGIN only); grants/revokes stay in the backup `purge`.

### Requests / notes to other WPs
- WP-desktop: release builds pass `version`, `bundle.createUpdaterArtifacts=true` and
  `plugins.updater.pubkey` (`vars.TAURI_UPDATER_PUBKEY`) via `tauri build --config`; `scan-binary.sh` runs on every
  OS build. Update manifest: `/updates/latest.json` (platform keys darwin-aarch64/x86_64 -> universal
  `.app.tar.gz`, windows-x86_64/aarch64 -> `.msi`, linux-x86_64/aarch64 -> AppImage).
- WP-web: `sha256sums_url` is in `Downloads`; `signature_url` is a signed `/downloads/.../<file>.asc` URL.
- WP-websec: `KC_HOSTNAME_ADMIN` now set (dev `http://kcadmin.<domain>:<port>/auth`); gate tests green on a fresh
  slot. Note: a slot whose Keycloak volume predates the step-up realm keeps the old realm (import skips an existing
  realm) -> 3 gate tests fail until `down -v`.
- WP-gateway: `api-b` replica available (see above).

### Known issues
- `ruff format --check server` flags pre-existing files (`db/models.py`, `settings.py`, `test_db.py`,
  `test_migrations.py`); not touched (others' in-flight edits).
- Keycloak in a slot was OOM-killed once at start (host memory); a second `up --wait` fixed it.
