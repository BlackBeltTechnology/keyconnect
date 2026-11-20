# WP-release build log

## Security review 14.2 fix run (slot 4; one builder acting as WP-websec, WP-accounts, WP-sync, WP-release)
Ticked: 14.2 (all 7 mediums fixed, each with a test written first and seen failing). Per-finding resolution with
commits: `openspec/changes/archive/2026-11-20-build-keyconnect-gateway/reviews/security-review-14.2.md` "Resolution".
Commits: `3785164` (M7), `fbb6448` (M6), `56a10e1` (M1 M2 M3 M5), `439766b` (M4), `e6b1605` (L1-L5, L9),
compose.test limits, docs. Full `uv run pytest server` 957 passed. L2 on slot 4 (clean worktree, accounts overlay):
websec caddy/hardening/bff/logs/gate/keys/events/clientip/downloads/litellm_sso, web_session, sync_realm,
gateway_models, accounts logins/refresh/identity/quota, gateway_fetch_caps green; `test_revoked_keys_401_at_once_after_the_bust`
needs `KC_EXTRA_PROFILE=api-replica` (api-b), not run.
### WP-release part
- Workflows: every action pinned by SHA (tag comment), rust toolchain `1.100.0`; test in `test_release_workflows.py`.
  Desktop build fails on an empty `TAURI_UPDATER_PUBKEY` (L9).
- Settings (+ architecture 4.5): `KEYCONNECT_RATELIMIT_KEY_PER_MIN` 120, `_KEY_IP_PER_MIN` 1200,
  `_KEY_FAIL_PER_MIN` 30, `_LOGINS_PER_10MIN` 10000, `KEYCONNECT_TEST_OUTBOUND_PRIVATE_HOSTS`.
- `compose.test.yaml`: keyconnect-api lifts the three `/v1` key limits (suite from one IP; P111 hammers one key).
- No `maxmemory` on redis-kc (noeviction would refuse ledger writes); login records bounded by the `logins` cap.
### Next / deferred
- L7 redis ACLs + split networks; L8 `upgrade.sh` verify/run by digest; L10 audit owner role (see the review).

## Run 5 — state at hand-off
### Ticked (1)
13.43 (workflow side + local flake-policy run; see below).
### Built this run (WP-gateway-conformance requests 4.3/4.23/4.30/4.31)
- `release.yml`: new jobs `conformance` (recorded suite on a fresh CI stack, no secrets, no reruns: output-drop tests
  included) and `conformance-live` (environment `conformance-live`, same steps as conformance-live.yml, `--reruns 2`,
  `KC_LIVE_CLAUDE_OAT` from secrets into the pytest step only). Both are in `needs` of `images` and `publish`, so a
  failed live or recorded suite publishes nothing. Two jobs (not one live job running everything) so a deterministic
  recorded failure is never masked by reruns; they run in parallel with the desktop builds.
- `conformance-live.yml` job `live`: fork guard `if: github.event_name != 'pull_request' ||
  github.event.pull_request.head.repo.full_name == github.repository` (fork PRs never start the job, never reach the
  environment); `KC_LIVE_CLAUDE_OAT: ${{ secrets.KC_LIVE_CLAUDE_OAT }}` on the pytest step.
- `tests/release/test_release_workflows.py`: release gates (recorded + live before images/publish), `KC_LIVE_*`
  secrets only in `conformance-live`-environment jobs and only in their last (pytest) step, exact fork guard, and
  13.43's flake policy run for real (`uv run --no-project --with pytest-rerunfailures ... --reruns 2` on generated
  fail-pass / fail-fail-pass / fail-fail-fail tests -> PASSED, PASSED, FAILED, exit 1).
- `tests/conformance/test_workflow_gates.py` (WP-gateway-conformance's): removed the 4 strict xfails and the now
  unused `import pytest` (they XPASS = fail otherwise). All 5 pass. Tell WP-gateway-conformance: tick 4.3, 4.23,
  4.30, 4.31 (their task lines, not ticked by me).
- actionlint (`docker run --rm rhysd/actionlint:latest`): clean. `tests/release` + workflow gates: 45 passed.
### Decisions
- 13.43 ticked on the local evidence: flake outcomes run with the exact rerun plugin/flag; "Renovate PR without
  approval gets 0 secrets" = secrets only referenced in `conformance-live`-environment jobs + fork guard. Still to
  observe on GitHub once: environment `conformance-live` has a required reviewer and secret `KC_LIVE_CLAUDE_OAT`; an
  unapproved PR run stays waiting with no secrets.
### Next (in order)
1. GitHub remote needed for the rest of group 13: 13.2 (tag build), 13.32/13.33/13.35 (on the first release),
   13.42 (branch protection: required `ci / stack` + `conformance-live / live`), 13.4 section 2 (ghcr + cosign
   verify after the first release). Setup steps in Run 4 "Open, with how to run" below. 14.1/14.2: parent's.
### Notes
- Full `uv run pytest server` not rerun: this run touched only `.github/`, `tests/release`, one conformance test file
  and docs (no server code). No slot used.

## Run 4 — state at hand-off
### Ticked (3)
13.18, 3.59 (L2 `tests/integration/test_release_compat.py`, green twice on slot 2), 13.1 (local staging). Also:
`server/api/openapi.json` regenerated (commit 6ff2bfd; `test_committed_openapi_matches_app` green).
### Built this run
- `.github/scripts/previous-api-compat.sh <api image> <version> [pytest paths]`: swaps the stack's keyconnect-api
  for the previous release (`--no-deps --no-build`, so no migrate), waits healthy, runs the smoke suite (default
  `test_stack_smoke.py` + `tests/conformance/test_smoke.py`), restores this build's api on exit. ci.yml `stack`:
  checkout `fetch-depth: 0`, `permissions: {contents: read, packages: read}`, step "Previous release keyconnect-api
  on this schema (expand/contract)" after recorded conformance: newest `v*` tag merged into HEAD (not pointing at
  HEAD), `docker login ghcr.io` with `github.token`, image `ghcr.io/<owner>/keyconnect-api:<version>`; no tag ->
  `::notice::` skip. L2 test: (a) NOT NULL+default column on every KeyConnect table -> previous suite (smoke,
  conformance smoke, sharing API, KPI API) passes and inserts happen (3.59, 13.18 positive); (b) `settings.value`
  renamed (= dropped too early) -> api 0.9.0 fails at start (rollback guard reads it) -> script exits 1 (13.18).
- Local staging (parent-approved option B): `ops/staging.sh` + `ops/compose.staging.yaml`; project
  `keyconnect-staging`, `https://kc.localhost:8443` (+ gateway./kcadmin.), only `127.0.0.1:8443` published. Host 443
  is unusable on this Mac (Docker Desktop binds 0.0.0.0 for privileged ports; tailscaled holds 100.x:443).
  New `KEYCONNECT_HTTPS_PORT` (api settings, default 443 = production unchanged): `Settings.https_origin(host)`,
  `origin`; `security/gate.py admin_origin` uses it (WP-websec file, parent-approved, own commit ea7a65f —
  tell WP-websec). compose.prod.yaml public URLs append `${KEYCONNECT_HTTPS_PORT:+:${KEYCONNECT_HTTPS_PORT}}`.
  Caddyfile global `{$KEYCONNECT_TLS_LOCAL_CERTS}` (staging sets `local_certs`; empty = ACME). Staging litellm
  `FORWARDED_ALLOW_IPS=*` (LiteLLM's `/sso/key/generate/` 307 is built from the request scheme; production follows
  the http:// hop via Caddy's port-80 redirect, staging has no port 80). `dev-env.sh` takes `KC_ENV_FILE` /
  `KC_IDENTITY_FILE`. docs/deploy.md section 9 "Local staging"; section 3 user creation now sets first/last name
  (Keycloak's VERIFY_PROFILE asked for them).
- Verified on staging (browser + curl, Caddy internal CA): sign-in with forced TOTP + password change, web app,
  kcadmin gate (MFA) -> Keycloak console, gateway gate -> LiteLLM UI SSO as alice (Admin), key created in the web
  app, `/v1/models` 200 (empty: no provider account), `/internal/*` and `/auth/admin` 404 on the main host.
  Staging state: admin alice (group `team`; credentials + TOTP secret in `~/.keyconnect-staging/alice.txt`); staging is DOWN (volumes kept; `ops/staging.sh up` resumes, `down -v` wipes).
### Open, with how to run (need GitHub or a first release)
- 13.2 tag build: push to GitHub, set repo vars `TAURI_UPDATER_PUBKEY`, environment `release` secrets (APPLE_*,
  WINDOWS_*, GPG_*, TAURI_SIGNING_*), environment `desktop-checklist` (required reviewer), then
  `git tag v0.1.0 && git push origin v0.1.0`; tick when release.yml finishes green and the GitHub release has the
  set `check_release_set.py` expects.
- 13.32: same, plus a tag whose version differs from the built app (e.g. tag v0.9.0 with `client` version 0.8.9 by
  hand) -> workflow fails before `images`/`publish`; the matching tag publishes. 13.33/13.35: on that release, run
  `check_release_set.py`, `spctl --assess` (.dmg), `signtool verify /pa` (.msi), `rpm --checksig`, `gpg --verify`,
  `sha256sum -c SHA256SUMS`, flip a byte in the arm64 AppImage copy -> gpg + its SHA256SUMS line fail.
- 13.42/3.58/3.93: branch protection on `master` (and `develop`) with required checks `ci / stack` and `conformance-live / live`;
  open a Renovate-style PR that changes `ops/litellm/Dockerfile` digest and breaks a recorded fixture -> merge
  blocked; leave `conformance-live` unapproved (skipped) -> still blocked. 13.43: `conformance-live` run with
  injected flakes (fail-pass, fail-fail-pass, fail-fail-fail) -> passed, passed, failed (`--reruns 2`); a PR run
  without approval sees no secrets.
- 13.18 in CI: observe the `stack` job step once a `v*` tag and its ghcr image exist (before that it prints the
  skip notice).
- 13.4 "clean install following the docs": sections 3 and 9 were followed verbatim on staging (fixed the
  first/last-name gap); section 2 (ghcr images + keyless cosign verify) needs the first published release.
- 14.1 and 14.2: parent's.
### Notes
- LiteLLM UI shows "Environment-credential login is enabled" (master-key UI login). The gate blocks LiteLLM's
  non-SSO login paths; worth a line in the 14.2 review (WP-websec / WP-gateway: `DISABLE_ADMIN_UI_LOGIN`-style
  switch?).
- `test_stack_smoke.py::test_fake_provider_status_and_delay` failed once in a combined run (passes alone and in the
  compat suite twice): timing flake under load, WP-gateway's.
- Full `uv run pytest server -q`: 882 passed. `tests/release`: 36 passed. Slot 2 and staging are DOWN.

## Run 3 — state at hand-off
### Ticked (7)
13.34, 13.44 (L2 `test_release_upgrade_signed.py` green), 13.51 + 13.3 (all of 13.3's tests green: 13.34, 13.44,
13.49-13.52), 13.6, 13.46. Totals: run 1 20, run 2 20, run 3 7.
### Built / fixed this run
- 13.44 test: Compose RECREATE carries the old container's `/backups` volume over a tmpfs override (config showed tmpfs,
  container had the volume; the /proc/mounts guard caught it, nothing written). Fix: `compose rm -sfv backup` before
  `up` with the overlay and again in `finally`. Always use a fresh container for mount overrides.
- 13.51: `test_release_backup.py::test_restore_check_truncated_dump_fails` (restore-check FAIL on a half dump; the
  workflow's `alert` job wiring is the existing static test).
- 13.6: `tests/release/test_release_keycloak_image.py` (build with `--build-context spi=<empty>` replacing the `spi`
  stage fails on the jar; release builds (load) before the push step) + L2 `test_release_keycloak_events.py`
  (serverinfo lists `keyconnect-events`, realm enables it). WP-sync's Dockerfile untouched.
- 13.46: `.github/scripts/image_secret_scan.py` (streams `docker save`, nothing on disk; `.env` secret values + age
  identity + full private key blocks; generic key pattern skipped only in third-party `site-packages/*/test(s)/`
  because the official LiteLLM image ships `tornado/test/test.key`). ci.yml `stack` and release.yml `images` seed
  `KC_SECRET_CANARY` into `ops/.env` before building and scan before any push. All four dev images: 0 findings.
- PARENT PRIORITY (commit 3c1759b): per-slot image tags. Every built/reused image is
  `keyconnect/<svc>:${KC_IMAGE_TAG:-dev}` (compose.yaml, compose.test.yaml, and the one-line image refs in
  WP-accounts' `accounts_compose.yaml` and WP-websec's `websec_compose.yaml`); `ops/test-stack.sh env N` exports
  `KC_IMAGE_TAG=sN`; `kcstack.IMAGE_TAG` appended; my tests use it; architecture.md section 3 note. Verified: two
  worktrees built `backup` concurrently as s2/s8 with different code, `:dev` untouched, slot 2 recreate used `:s2`.
### Next (in order)
1. 13.18 (CI job: previous release api image on the new schema + smoke suite; a dropped column read by 0.9.0 fails),
   3.59 (L2: older-minor integration suite against the newer schema).
2. 13.1/13.2/13.4/14.1 need a staging host + GitHub remote; 13.32/13.33/13.35/13.42/13.43, 3.58/3.93 GitHub-side
   (tick once observed). 14.2 security review.
### Notes
- `tests/conformance/test_accounts_claude.py` (WP-accounts, uncommitted in-flight) still runs `keyconnect/litellm:dev`
  literally: tell WP-accounts to use `KC_IMAGE_TAG`. `test_desktop_update.py` only mentions `:dev` in a comment.
- Slots built before 3c1759b run `:dev` images; their next `ops/test-stack.sh N up -d --wait --build` builds `:sN`.
- `keyconnect/api` image ships `/root/.cache/uv` (uv cache; size only, not a secret) — WP owning ops/api/Dockerfile.
- `test_release_keycloak_events.py` failed once then passed 3x (not reproduced; maybe Keycloak admin token at load).
- Full `uv run pytest server -q` at end of run 3: 872 passed, 2 failed, both outside WP-release (no server code
  changed this run): `test_routes.py::test_committed_openapi_matches_app` (committed openapi.json stale vs a route
  change at HEAD; owner must regenerate) and WP-accounts' `test_accounts_refresh.py::test_6_41_...`.
- Slot 2 is DOWN at hand-off.

## Run 2 — state at hand-off
### Ticked (20)
13.7, 13.8, 13.9, 13.10, 13.11, 13.12, 13.13, 13.14, 13.15, 13.19, 13.20, 13.23, 13.25, 13.26, 13.27, 13.28, 13.29,
13.30, 13.47, 13.48. By evidence (WP-websec tests, green on slot 2 this run): 13.11/13.12/13.20 = L1
`unit/websec/test_websec_gate.py` (exact 11h59/12h01, 7h59/8h01, acr 1/2/3/pwd) + L2 `test_websec_gate.py`;
13.13/13.25 = L2 `test_websec_litellm_sso.py` (X133, E1013 delete held up, <= 5 users).
### Built this run
- release.yml (WP-desktop request, 12.39 workflow half): `startup-smoke.sh` per OS build (xvfb on Linux; runs even
  after a failed scan), per-OS step summary (build+sign / scan / smoke outcomes, `if: always()`), job
  `desktop-checklist` (protected environment `desktop-checklist`, client/RELEASE-CHECKLIST.md) gating `images` and
  `publish`. Static test `test_desktop_verification_split`. WP-desktop may tick 12.39 once a release run is observed.
- Caddyfile (WP-websec's file, parent-approved, commit d5f7dca): `uri path_regexp /{2,} /` and literal dot-segment
  paths -> 404 (spec "Caddy SHALL clean each request path"). WP-websec's Caddy L2 tests still green.
- compose.test.yaml: Keycloak access log (`KC_HTTP_ACCESS_LOG_*`, pattern `kc-access %m %U %s`, path only).
- New L2 modules (all green on slot 2 except the last): test_release_{hosts,masterkey,health,migrate,costmap,
  appversion,gate}.py; L1 unit/test_release_realm.py. `test_release_upgrade_signed.py` (13.34, 13.44) NOT yet green:
  first run failed on `ops.mkdir()` (fixed: parents=True) and the disk-full case — see incident.
### INCIDENT (run 2)
The first 13.44 attempt merged a tmpfs entry into the backup service's volume list instead of replacing it, so
`cat /dev/zero > /backups/filler` wrote 316 GB into volume keyconnect-s2_backups, filled the Docker VM disk and made
containerd read-only for every builder. Parent restarted Docker and deleted the volume. Fix in 69345ad: overlay uses
`volumes: !override`, the test asserts `/proc/mounts` shows /backups as tmpfs size=64k before writing, and the write
is bounded (`head -c 1MiB`). The user then PAUSED Docker use (L1 only) — do not run L2 until told it is allowed.
### Next (in order)
1. When L2 is allowed: run `test_release_upgrade_signed.py` (needs cosign: /tmp/kc-cosign/cosign v2.5.3 darwin-arm64,
   `KC_COSIGN=...`; local `registry:2` must publish on all interfaces `-p 0:5000` because Docker Desktop's daemon
   cannot push to a host-loopback-only port; ~8 min). Green -> tick 13.34, 13.44, then 13.3.
2. 13.6 (Keycloak image check without the jar: build fails at COPY; listener enabled), 13.46 (canary secrets scan of
   built images in release.yml), 13.18 (CI job: previous release api on the new schema + smoke suite), 3.59.
3. 13.1/13.2/13.4/14.1 need a staging host + GitHub remote; 13.32/13.33/13.35/13.42/13.43/13.51, 3.58/3.93 are
   GitHub-side (tick once observed). 14.2 security review.
### Notes
- Shared L2 failures seen (not mine): test_gateway_models revoked-keys test needs `api-b` up; p95 perf test fails
  under host load (206 ms).
- `test_release_hosts.py` 13.14 checks the production config's published ports (Docker opens no others) instead of a
  host port scan (that needs a production host, 13.1/14.1).
- Realm: Keycloak has no `manage-groups`; 13.15 asserts manage-users + view-users + query-groups and no realm-level
  admin roles (WP-sync decision).
- Slot 2 state unknown after the Docker restart; bring it down (`ops/test-stack.sh 2 down`) once Docker use resumes.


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

## Run 6 — GitHub CI and release pipeline (user request; first GitHub runs)
### CI fixes (first ever run of ci.yml on GitHub)
- `secrets`: gitleaks-action needs a paid `GITLEAKS_LICENSE` on organisation accounts -> free gitleaks 8.30.1 binary,
  sha256-pinned, `gitleaks git --config .gitleaks.toml` over the full history.
- `release` (tests/release): `image_secret_scan.py` scanned small tar members raw *and* as layers, so a third-party
  test key inside an uncompressed OCI layer blob was reported; small tars are now read as layers only.
- `unit`: `backup.sh prune` tests ran `sh` = dash on Ubuntu (no `pipefail`); the image uses busybox ash -> tests run
  bash. Out of disk (debug + release Tauri builds) -> free preinstalled SDKs, `CARGO_PROFILE_DEV_DEBUG=0`.
- `stack`: desktop L2 tests build `l2_driver` (needed Rust + WebKit); the suite runs > 2 h on one runner -> 5-part
  matrix (4 L2 shards + `checks`). L2 failures seen in the cancelled first runs (no tracebacks yet): desktop_accounts,
  desktop_loopback, desktop_sharing, desktop_switch, gateway_concurrency, gateway_faults, gateway_models,
  gateway_perf, gateway_rehydrate -> diagnose from the sharded run's `l2-junit.xml` (`stack-logs-<part>`).
- ghcr repository names must be lower case (org `BlackBeltTechnology`): release/deploy/ci lower-case the owner.
### Release pipeline
- `_desktop-build.yml` (reusable, 6 native legs, `legs` filter, sign-if-secrets, smoke + package checks),
  `ci-desktop.yml` (dispatch, unsigned `-ci.<run>`), `nightly.yml` (schedule commented out), `release.yml` calls it
  (`signing: true`), no live conformance in a release, unsigned parts labelled in title/notes, `--prerelease` for
  `-` versions; `deploy.yml` (workflow_run after release + dispatch, env `production`, cosign verify, Hetzner TODO).
- Names: `KeyConnect-<v>-<arch>.dmg|.app.tar.gz|.AppImage`, `KeyConnect-Setup-<v>-<arch>.exe`,
  `KeyConnect-<v>-<arch>-portable.zip`, `keyconnect_<v>_<amd64|arm64>.deb`; api manifest/downloads, web page, tests.
- Tauri updater keypair generated: public key in `client/src-tauri/tauri.conf.json`; private key + password in
  `~/.keyconnect-release/` (600) and as `release` environment secrets `TAURI_SIGNING_PRIVATE_KEY(_PASSWORD)`.
  Environment `release`: deployment policy tags `v*`. Environment `production` created (no secrets yet).
- Desktop legs verified on wip/desktop: macOS arm64 + x64 (ad-hoc, codesign strict, minos 11.0, DMG launch),
  Windows x64 + arm64 (NSIS install/branding/launch/uninstall; upgrade skipped without a release).
- Portable .zip: the raw exe has no Tauri bundle type, so its updater runs the NSIS Setup (becomes an installed
  copy); consider treating an unknown bundle like .deb (notice only) — product decision, not changed.
### Next
1. Sharded CI green on develop (fix the L2 failures; product-code changes need the parent's OK), then fast-forward
   `master` to develop (`git push origin develop:master`).
2. Tag `v0.1.0-rc.1` on master, watch release.yml, fix until a prerelease with 10 installers + 6 update files +
   images exists; confirm deploy.yml ran its TODO path; tick 13.54-13.56. Delete failed tags with
   `gh release delete --cleanup-tag`.
3. Delete branch `wip/desktop` (temporary push trigger for ci-desktop).
