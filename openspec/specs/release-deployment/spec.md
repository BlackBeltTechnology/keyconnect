# release-deployment Specification

## Purpose
Defines how KeyConnect is deployed (a setup of modules run by the deployment script, see deployment-modules and deployment-examples), the CI release of signed images and signed installers per version, how the server serves installers and app updates, and the health checks and backups that keep it running.

## Requirements

### Requirement: One Docker Compose stack
KeyConnect SHALL be deployed from its released images by the deployment script, running the modules named in the operator's setup, with a pinned `KEYCONNECT_VERSION`.
- **Application services:** `litellm` (with the plugin), `keyconnect-api` and an edge.
- **Bundled or external, per the setup:** `keycloak` (KeyConnect login theme and `keyconnect-events` listener pre-built), `postgres`, `redis` (LiteLLM), `redis-kc` (KeyConnect ledger).
- **Optional:** `backup`.
- **One-shot jobs:** `migrate`, `model-map-init`, `realm-sync`, `installers-init`.

Host, domain and every service address SHALL be settings. Nothing ships with a fixed domain or a fixed stack.

#### Scenario: Fresh deployment
- **WHEN** an operator copies the `single-host` example, fills in its settings and runs the deployment script's `up`
- **THEN** the edge, `litellm`, `keyconnect-api`, `keycloak`, `postgres`, `redis`, `redis-kc` and `backup` run healthy at the version set in `KEYCONNECT_VERSION`
- **AND** `migrate`, `model-map-init`, `realm-sync` and `installers-init` have exited with code 0

#### Scenario: Operator-chosen domain
- **WHEN** the operator sets the domain to `keyconnect.example.com`
- **THEN** the stack serves KeyConnect at `https://keyconnect.example.com` without rebuilding any image

#### Scenario: Managed data services
- **WHEN** the setup points Postgres and both Redis instances at external URLs
- **THEN** no `postgres`, `redis` or `redis-kc` container runs and every service uses the external URLs

#### Scenario: No metrics tool in the stack
- **WHEN** the `single-host` example is inspected
- **THEN** it defines no service other than the services and one-shot jobs listed above

### Requirement: Two hosts with TLS
The edge SHALL serve two hosts over TLS:
- `<domain>`: web client, `/api`, `/auth`, `/v1`.
- The LiteLLM admin host (see litellm-admin).

The LiteLLM admin hostname is a setting, with default `gateway.<domain>`. Certificates SHALL come from the source the setup chooses:
- automatic ACME;
- operator-supplied files;
- an internal CA;
- a front proxy that terminates TLS.

On `<domain>` the path `/auth/admin` MUST be blocked.

#### Scenario: Keycloak admin console only on its host
- **WHEN** a client requests `https://<domain>/auth/admin/master/console/`
- **THEN** the edge answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Doubled slash does not bypass the block
- **WHEN** a client requests `https://<domain>/auth//admin/master/console/`
- **THEN** the edge answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Certificates for every host
- **WHEN** the `single-host` example starts with domain `keyconnect.example.com`
- **THEN** `keyconnect.example.com` and `gateway.keyconnect.example.com` are served over valid TLS and no certificate is requested for `kcadmin.keyconnect.example.com`

#### Scenario: TLS at the operator's proxy
- **WHEN** the setup's front proxy terminates TLS for both hosts and forwards plain HTTP to the KeyConnect edge
- **THEN** both hosts are served over the operator's certificates and the KeyConnect edge requests no certificate

### Requirement: Keycloak hostname topology
Keycloak SHALL run with:
- `KC_HTTP_RELATIVE_PATH=/auth`;
- the public URL's host as its hostname;
- no public admin hostname (`KC_HOSTNAME_ADMIN` unset; the admin console is reached only on the internal network).

The edge SHALL clean each request path before matching routes (collapse `//` or refuse it with 404; refuse `.`/`..` segments with 404) and MUST block `/auth/admin` on `<domain>`. Encoded slashes (`%2F`) MUST be rejected everywhere except inside `/v1/models/{id}`, where `%2F` is decoded to `/`.

#### Scenario: Keycloak URLs
- **WHEN** the stack runs with domain `keyconnect.example.com` and realm `keyconnect`
- **THEN** the issuer is `https://keyconnect.example.com/auth/realms/keyconnect` and no public URL serves the admin console

#### Scenario: Custom admin hostname
- **WHEN** an operator sets an old Keycloak admin hostname setting
- **THEN** preflight warns that the setting is no longer used and starts without it

#### Scenario: Dot segments do not bypass the block
- **WHEN** a client requests `https://<domain>/auth/realms/../admin/master/console/`
- **THEN** the edge answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Encoded slash does not bypass the block
- **WHEN** a client requests `https://<domain>/auth%2Fadmin/master/console/`
- **THEN** the edge refuses the request and it does not reach Keycloak

#### Scenario: Encoded slash in a model id
- **WHEN** a client requests `GET https://<domain>/v1/models/anthropic%2Fclaude-sonnet-4-5`
- **THEN** keyconnect-api answers for the model id `anthropic/claude-sonnet-4-5`

### Requirement: Path routing on the main host
On `<domain>` the edge SHALL route as follows:
- `POST` `/v1/responses`, `/v1/chat/completions` and `/v1/messages` to LiteLLM;
- `POST /v1/messages/count_tokens`, `GET /v1/models` and `GET /v1/models/{id}` to keyconnect-api;
- every other `/v1` path or method to HTTP 404;
- `/auth/*` to Keycloak;
- `/internal/*` to HTTP 404;
- every other path to keyconnect-api.

Matchers MUST be segment-exact (`/api/*`). These rules belong to the edge route contract and hold for any edge implementation.

#### Scenario: Model list goes to keyconnect-api
- **WHEN** a client requests `GET https://<domain>/v1/models` and `GET https://<domain>/v1/models/anthropic/claude-sonnet-4-5`
- **THEN** both are answered by keyconnect-api

#### Scenario: Inference goes to LiteLLM
- **WHEN** a client requests `POST https://<domain>/v1/responses`
- **THEN** it is answered by LiteLLM without passing through keyconnect-api

#### Scenario: Other v1 path refused
- **WHEN** a client requests `GET https://<domain>/v1/model/info` or `POST https://<domain>/v1/files`
- **THEN** the edge answers HTTP 404 and the request does not reach LiteLLM

#### Scenario: Internal path refused
- **WHEN** a client requests `POST https://<domain>/internal/authz`
- **THEN** the edge answers HTTP 404 and the request does not reach keyconnect-api

#### Scenario: Segment-exact API matcher
- **WHEN** a signed-in user requests `https://<domain>/api-access`
- **THEN** keyconnect-api answers with the web client's API access page, not an `/api/*` API response

#### Scenario: Metrics pages go to keyconnect-api
- **WHEN** a signed-in user requests `https://<domain>/metrics/cost`
- **THEN** keyconnect-api answers with the web client

### Requirement: Management paths blocked on the main host
LiteLLM management paths (`/key/*`, `/model/*`, `/team/*`, `/user/*`, `/reload/*`, `/config/*`, `/global/*`, `/spend/*` and every other non-inference path) SHALL never reach LiteLLM from `<domain>`. keyconnect-api MUST reach LiteLLM management only on the deployment's internal network, at the LiteLLM address setting.

#### Scenario: Key management from outside
- **WHEN** a client requests `POST https://<domain>/key/generate` with a valid API key
- **THEN** the answer is HTTP 404 and the request does not reach LiteLLM

### Requirement: Auth gate on admin hosts
The edge SHALL apply its auth check against keyconnect-api `/internal/authz` only to the LiteLLM admin host (default `gateway.<domain>`). The gate allows a request only when all of these hold:
- it carries that host's session from OIDC client `kc-gate`;
- the user holds KeyConnect's `keyconnect-admin` role and is not suspended (membership);
- the admin's second check is within the period: `acr` 2 in this sign-in, or a recorded second check younger than `KEYCONNECT_ADMIN_CHECK_DAYS` (web-security);
- the user signed in within 12 hours (`max_age`).

LiteLLM UI password, virtual key and master key login MUST be blocked at the gate.

#### Scenario: Member opens the gateway host
- **WHEN** a signed-in member without `keyconnect-admin` opens `https://gateway.<domain>/ui`
- **THEN** the auth gate refuses with HTTP 403 and the request does not reach LiteLLM

#### Scenario: Admin management call
- **WHEN** an admin with a valid `gateway.<domain>` session requests `GET https://gateway.<domain>/key/list`
- **THEN** the request reaches LiteLLM

#### Scenario: LiteLLM UI signs in with SSO
- **WHEN** an admin passes the gate and opens `https://gateway.<domain>/ui`
- **THEN** LiteLLM's UI signs in through its own SSO with Keycloak client `litellm-admin` without asking for a password again

#### Scenario: Admin without second factor
- **WHEN** an admin whose last second check is 31 days old and whose token `acr` shows a password sign-in requests `https://gateway.<domain>/ui`
- **THEN** the gate refuses and sends the admin to Keycloak for one code or a passkey

### Requirement: Second factor level at the gate
The gate SHALL use Keycloak's step-up level mapping: level 1 is one check (passkey or password); level 2 is a passkey sign-in with user verification, or a password plus an authenticator code. A passkey sign-in SHALL reach level 2 on its own. The gate SHALL record the time of each level-2 sign-in per admin and accept level 1 while that record is younger than `KEYCONNECT_ADMIN_CHECK_DAYS`.

#### Scenario: Password only
- **WHEN** an admin's gate token carries `acr` "1" and their last recorded second check is 31 days old
- **THEN** the gate refuses `https://gateway.<domain>/ui` and asks Keycloak for level 2 (one code or a passkey)

#### Scenario: Passkey only
- **WHEN** an admin opens `https://gateway.<domain>/ui` and signs in with a passkey alone
- **THEN** Keycloak issues `acr` "mfa" (level 2) without asking for a password or code and the gate opens LiteLLM

#### Scenario: Password and code
- **WHEN** an admin with an authenticator app whose last second check is 31 days old signs in with a password
- **THEN** Keycloak asks for one code, the gate records the check, and for the next 30 days no code is asked

### Requirement: Realm settings reach an existing realm
Keycloak imports the shipped realm only on its first start. On every `up`, a one-shot `realm-sync` service (keycloak-config-cli, pinned by digest) SHALL apply `ops/keycloak/realm/keyconnect-realm.json` to the running `keyconnect` realm after Keycloak is healthy: flows, policies, clients, roles and required actions. It MUST NOT delete users, groups or anything missing from the file, and an unchanged file SHALL change nothing. The proxy SHALL start only after it succeeded.

#### Scenario: Upgrade brings new realm settings
- **WHEN** a realm imported by an older release, with users in groups, is started with a newer realm file
- **THEN** the new flow and policy are in the realm and every user, credential and group membership is unchanged

#### Scenario: Unchanged realm file
- **WHEN** `realm-sync` runs again with the same file
- **THEN** the realm, its flows and its users are exactly as before

### Requirement: Admin gate session and seats
The gate session SHALL last at most 8 hours, and `/internal/authz` MUST re-check KeyConnect's `keyconnect-admin` role, the user's status and the session on every request. The gate MUST refuse `gateway.<domain>` to admins beyond the first 5 by admin grant time with "LiteLLM admin seats are full", so LiteLLM never creates a 6th user.

#### Scenario: Role removed mid-session
- **WHEN** an admin's `keyconnect-admin` role is removed in the plugin while their gate session is 1 hour old
- **THEN** their next request to `gateway.<domain>` is refused with HTTP 403

#### Scenario: Sixth admin
- **WHEN** a sixth user is granted `keyconnect-admin` and opens `https://gateway.<domain>/ui`
- **THEN** the gate refuses with "LiteLLM admin seats are full" and LiteLLM has still 5 users

#### Scenario: Gate session expires
- **WHEN** an admin's gate session is 8 hours old
- **THEN** the next request to `gateway.<domain>` signs in again through Keycloak

### Requirement: Freed admin seat
When one of the first 5 admins loses `keyconnect-admin`, the gate SHALL admit the next admin by grant time only after KeyConnect confirms that the old admin's LiteLLM user is deleted.

#### Scenario: Seat freed
- **WHEN** admin 2 of 6 loses `keyconnect-admin` and KeyConnect has not yet deleted their LiteLLM user
- **THEN** admin 6 is still refused with "LiteLLM admin seats are full" and is admitted after the deletion is confirmed, with LiteLLM never holding more than 5 users

### Requirement: Break-glass and first admin
`docs/deploy.md` SHALL document two break-glass steps:
- creating the first admin with `kc.sh bootstrap-admin`;
- reaching the LiteLLM UI with the master key from inside the deployment's internal network, for example by `docker compose exec` or an SSH tunnel.

The LiteLLM UI port MUST NOT be published on any host interface. Only the edge's entry points, as the setup publishes them, are reachable from outside.

#### Scenario: Internal LiteLLM UI port
- **WHEN** the published ports of the running stack are listed
- **THEN** only the edge's ports are published and the LiteLLM UI port is reachable only inside the internal network

#### Scenario: No host ports behind a front proxy
- **WHEN** the setup puts the KeyConnect edge on the operator's proxy network and publishes nothing
- **THEN** no KeyConnect container publishes a host port

### Requirement: Master key kept internal
The LiteLLM master key SHALL be set only in the environment of `litellm` and `keyconnect-api` and MUST never be written to any log.

#### Scenario: Log scan
- **WHEN** every container's logs from a full conformance run are searched for the master key value
- **THEN** no match is found

### Requirement: Separate databases
Postgres SHALL hold separate databases for LiteLLM, KeyConnect and Keycloak, each owned by its own service. KPI data comes from KeyConnect's own `request_events` table. keyconnect-api's only access outside its database MUST be a read-only role on LiteLLM's spend tables, used only for a cost cross-check (usage-kpis).

#### Scenario: Database isolation
- **WHEN** the stack is running
- **THEN** LiteLLM, keyconnect-api and Keycloak each connect to their own Postgres database
- **AND** keyconnect-api's role on the LiteLLM database has only SELECT on the spend log tables

### Requirement: Separate Redis for the KeyConnect ledger
`redis` SHALL hold LiteLLM routing state and rate limit counters across replicas. `redis-kc` SHALL hold only KeyConnect's live ledger under `kc:` (gateway-runtime), with `maxmemory-policy noeviction`, AOF on and a named volume. Gifts, queue, cooldowns, limits, membership and sharing rules MUST be rehydrated from Postgres at start; pins and reservations are ephemeral.

#### Scenario: Namespaces
- **WHEN** the keys of both Redis instances of a running stack are listed
- **THEN** every key in `redis-kc` starts with `kc:` and no key in `redis` does

#### Scenario: Ledger survives a restart
- **WHEN** `redis-kc` is restarted with its volume removed while 2 gifts and a 3-item queue exist
- **THEN** after keyconnect-api rehydrates, both gifts and the queue order are back in `redis-kc`

### Requirement: Migrations before start
The one-shot `migrate` job SHALL apply only the KeyConnect database schema and finish successfully before keyconnect-api starts. LiteLLM and Keycloak migrate their own databases at startup.

#### Scenario: Upgrade with a schema change
- **WHEN** a new version with a KeyConnect schema migration is deployed
- **THEN** the migration completes before keyconnect-api starts on the new version

#### Scenario: Migration fails
- **WHEN** the migration job fails
- **THEN** keyconnect-api does not start on the new version

### Requirement: Expand and contract migrations
KeyConnect migrations SHALL be expand and contract: release N only expands, and a contract step ships no earlier than release N+1, so version N-1 of keyconnect-api runs correctly on schema N. Rollback SHALL be supported for one minor version. On a rollback by more than one minor version keyconnect-api MUST exit non-zero at startup with "rollback beyond one minor; restore the backup".

#### Scenario: Previous version on new schema
- **WHEN** keyconnect-api 0.9.0 starts against a database migrated by 0.10.0
- **THEN** it starts healthy and the conformance smoke suite passes

#### Scenario: Rollback by two minors
- **WHEN** keyconnect-api 0.8.0 starts against a database migrated by 0.10.0
- **THEN** it exits non-zero with "rollback beyond one minor; restore the backup"

### Requirement: Local model cost map
The `model-map-init` job SHALL extract `model_prices_and_context_window_backup.json` from the pinned LiteLLM image into a volume keyed by the LiteLLM digest. keyconnect-api serves the map with the catalog overlay at `LITELLM_MODEL_COST_MAP_URL` (gateway-runtime). LiteLLM MUST depend on keyconnect-api being healthy and has no GitHub fallback.

#### Scenario: Map missing
- **WHEN** keyconnect-api serves no model cost map at `LITELLM_MODEL_COST_MAP_URL`
- **THEN** LiteLLM exits with an error and makes no request to GitHub

#### Scenario: New LiteLLM digest
- **WHEN** the stack is updated to a release with a different LiteLLM digest
- **THEN** `model-map-init` writes the map into a new volume path for that digest before LiteLLM starts

### Requirement: Refuse to start on another map
The served map SHALL carry a sentinel entry `kc_map_version`. The plugin MUST assert it at startup and raise if it is missing, so LiteLLM fails to boot rather than run on another map.

#### Scenario: Bundled map instead of the served one
- **WHEN** LiteLLM starts with a cost map that has no `kc_map_version` entry
- **THEN** the plugin raises at startup and LiteLLM does not boot

### Requirement: Plugin installed without changing LiteLLM
The `litellm` image SHALL be the official pinned image plus the plugin installed with `pip install --no-deps` and pinned compatible dependencies. A build check MUST prove by file hashes that LiteLLM's own files are unchanged.

#### Scenario: Plugin pulls a LiteLLM change
- **WHEN** installing the plugin would replace any file of the LiteLLM package
- **THEN** the hash check fails and the image is not published

### Requirement: Versioned release from CI
On a release tag CI SHALL build multi-arch (amd64 and arm64) images, the desktop installers, the update files each with its Tauri `.sig` signature and a `SHA256SUMS` file, all with the same version, and publish them to the registry. CI builds no update manifest; keyconnect-api builds it at runtime. Installers MUST be built in CI, never on the server. A pre-release version is published as a GitHub pre-release. Before anything is published the release SHALL run every stack test on the tagged code (L2 integration including the overlay tests, recorded conformance, image checks, previous-release api, L3 end-to-end), the deployment examples and each platform's install test; a failure blocks the release. A release runs no live conformance (no real model call). Push and pull request CI SHALL run only the fast tests (lint, types, L1, release-script checks, secret scan) and no stack.

#### Scenario: Tag v0.9.0
- **WHEN** the tag for version 0.9.0 is pushed
- **THEN** the registry holds amd64 and arm64 images for 0.9.0, the 0.9.0 installers, the 0.9.0 update files with their `.sig` files and `SHA256SUMS`

#### Scenario: Pre-release tag
- **WHEN** the tag `v0.1.0-rc.1` is pushed
- **THEN** the GitHub release for 0.1.0-rc.1 is marked as a pre-release and no live conformance test runs

#### Scenario: Integration failure blocks the release
- **WHEN** an L2 integration test fails in the release run for 0.9.0
- **THEN** no image is pushed, no GitHub release is created and `master` does not move

#### Scenario: Push CI is fast
- **WHEN** a commit is pushed to `develop`
- **THEN** CI runs lint, types, L1, the release-script checks and the secret scan, and starts no compose stack

#### Scenario: Release dry run
- **WHEN** the release workflow is started by hand on a branch with `dry_run` true and the manifests at version 0.1.0
- **THEN** every job up to the offline install smoke runs for 0.1.0 outside the `release` environment, including every stack test, the images are built but not pushed (the offline image sets come from a registry local to the runner), nothing is signed, no update `.sig` is expected, and all files are uploaded as workflow artifacts
- **AND** no tag, no GitHub release and no registry image is created; the publish job only records the release command it would run (not a pre-release for 0.1.0)
- **AND** a manual start with `dry_run` false fails: only a version tag publishes

### Requirement: Tag-driven release
Pushing a version tag `vX.Y.Z[-pre]` on a commit of `develop` (the work branch, the only branch releases are tagged from) SHALL be the whole release; `master` only follows published releases (moved by the release workflow, never pushed to by hand, no CI); nobody bumps a version by hand and there are no release branches. Before anything builds, the release workflow SHALL stamp the tag's version into every version location (desktop, web, server packages, lockfile entries of the workspace packages only, `__version__`, the OpenAPI contract, the production `.env` example) and add a CHANGELOG section from the commit subjects since the previous tag unless one exists (a section `## Unreleased` gets the version and date instead; a pre-release leaves it), commit that as `release X.Y.Z: version stamp [skip ci]` and move the tag to the stamp commit; every later job SHALL build that commit. Only after the release is published SHALL the workflow bring `master` to the stamp commit and merge `master` back into `develop`; a failed or cancelled run MUST NOT move a branch. Both branches SHALL be protected: neither can be deleted or force-pushed, nobody can push to `master`, and `develop` changes only through a pull request with green CI checks; the only exception is the deploy key of the final branch job, readable only by a run started by a version tag. The release text SHALL start with the CHANGELOG section of the version, breaking changes first. A stable version SHALL be published as the repository's Latest release; a pre-release MUST NOT become Latest. Only the stamp job and the final branch job may write to the repository.

#### Scenario: Tag to release
- **WHEN** `v0.2.0` is pushed on a `develop` commit whose manifests say 0.1.9
- **THEN** a `release 0.2.0: version stamp [skip ci]` commit by github-actions[bot] sets 0.2.0 in every location and adds `## 0.2.0 (<date>)` to the CHANGELOG, `v0.2.0` points at the stamp commit
- **AND** the images, installers and server bundle are built from the stamp commit and published as release 0.2.0, marked Latest
- **AND** after the publish `master` fast-forwards to the stamp commit and `develop` gets a no-ff merge of `master`

#### Scenario: Release text
- **WHEN** a version is released whose CHANGELOG section lists breaking changes
- **THEN** the release text shows them first, then the other changes, then how to go back to the previous version

#### Scenario: Failed release moves no branch
- **WHEN** a release run fails or is cancelled after the stamp job
- **THEN** `master` and `develop` are where they were, and re-running the run reuses the tag's stamp commit

#### Scenario: Direct push is refused
- **WHEN** anyone, also a repository admin, pushes a commit to `master` or `develop`
- **THEN** GitHub refuses the push and the branch does not move

#### Scenario: Pre-release is never Latest
- **WHEN** `v0.3.0-rc.1` is released
- **THEN** it is published as a prerelease and the Latest release stays the newest stable one

#### Scenario: Tag outside develop
- **WHEN** a version tag is pushed on a commit not reachable from `origin/develop` (for example a commit only on `master`)
- **THEN** the stamp job fails, nothing is committed, pushed, built or published

#### Scenario: Re-run does not double-stamp
- **WHEN** a release run is re-run, or the stamp job's own forced tag push reaches the workflow
- **THEN** no second stamp commit is made (the tag's stamp commit is reused; a stamp commit is deterministic) and the moved-tag push starts no second release

#### Scenario: Dry run stamps the workspace only
- **WHEN** the release workflow is started by hand with `dry_run` true and version 0.2.0
- **THEN** every job stamps 0.2.0 into its own checkout and builds it, and no commit, push or tag move happens

#### Scenario: A new version location
- **WHEN** a tracked file starts to carry the current version outside the known locations
- **THEN** the release tests fail until the stamp script covers it or names it as no location

### Requirement: Release file names
The release step SHALL name every file product-prefixed, versioned and arch-tagged (`x64` or `arm64`), never a bare `Setup.exe`: `KeyConnect-<version>-<arch>.dmg`, `KeyConnect-Setup-<version>-<arch>.exe`, `KeyConnect-<version>-<arch>-portable.zip`, `KeyConnect-<version>-<arch>.AppImage`, `keyconnect_<version>_<amd64|arm64>.deb` (Debian convention) and `KeyConnect-<version>-<arch>.app.tar.gz` (macOS update file).

#### Scenario: Release names
- **WHEN** release 0.9.0 is built
- **THEN** the Windows x64 installer is `KeyConnect-Setup-0.9.0-x64.exe`, the arm64 Debian package `keyconnect_0.9.0_arm64.deb`, and no file is named `Setup.exe`, `.msi` or `.rpm`

### Requirement: Installers per platform
CI SHALL build on native runners (one reusable build workflow, called by the release workflow): a macOS `.dmg` for arm64 and x64; a Windows NSIS `Setup.exe` and a portable `.zip` for x64 and ARM64; a Linux AppImage and `.deb` for both x86_64 and arm64. Each platform leg SHALL test its own install (macOS launch from the DMG, AppImage and `.deb` on the oldest supported Ubuntu, NSIS install, launch, uninstall and upgrade). Installers MUST NOT contain a server address, domain or group, so the same files serve every deployment.

#### Scenario: Installer set for a release
- **WHEN** release 0.9.0 is built
- **THEN** it contains 2 macOS installers, 4 Windows files (Setup.exe and portable .zip for x64 and ARM64) and 4 Linux installers (AppImage and .deb for x86_64 and arm64), each named with version 0.9.0
- **AND** it contains the update files with their `.sig` files: the 2 macOS `.app.tar.gz` files, the 2 Windows Setup.exe files and the 2 AppImages

#### Scenario: Install test fails
- **WHEN** the NSIS install of the 0.9.0 Windows x64 Setup.exe fails on its runner
- **THEN** the release is not published

#### Scenario: Generic installer
- **WHEN** the same installer file is downloaded from two different KeyConnect servers
- **THEN** the files are byte-identical and contain no server address or group

### Requirement: Signed images
Every published image SHALL be signed with cosign. The deployment script's `up` and `upgrade` MUST verify the signature of every KeyConnect image before starting anything. An operator MAY declare their own local builds with one local image prefix (`KEYCONNECT_LOCAL_IMAGES`); images under it are not checked, everything else is.

#### Scenario: Unsigned image refused
- **WHEN** the deployment script's `upgrade` pulls a `keyconnect-api` image whose cosign signature does not verify against the KeyConnect signing identity
- **THEN** the upgrade stops and the running version is unchanged

#### Scenario: First install verifies too
- **WHEN** the deployment script's `up` starts a setup whose `keyconnect-api` image has no valid signature
- **THEN** it stops before any module starts and before any preflight hook runs (a preflight may run an image)

#### Scenario: Local builds declared by a local prefix
- **WHEN** the setup sets `KEYCONNECT_LOCAL_IMAGES=keyconnect-local` and its KeyConnect images are `keyconnect-local/...` builds present on the machine
- **THEN** `up` starts them without a signature check, names each skipped image, warns that this is not for production, and still verifies every signed image outside that prefix

#### Scenario: Local prefix cannot name a registry
- **WHEN** `KEYCONNECT_LOCAL_IMAGES` contains a `.`, `:` or `/`, or is `localhost`
- **THEN** the deployment script refuses the setup before anything starts

#### Scenario: Missing local build
- **WHEN** a declared local image is not present on the machine
- **THEN** `up` stops before any module starts, saying that Docker would pull it from Docker Hub

#### Scenario: Offline image set
- **WHEN** the setup installs or upgrades from a release's offline image set whose checksum matches the release's `SHA256SUMS`
- **THEN** the set is loaded before anything else, no registry signature is checked (there is no registry), the set's checksum is the check, the digest-pinned images run by their loaded tags and nothing is pulled
- **AND** a set that does not match `SHA256SUMS` stops `check`, `up` and `upgrade` before any backup or change

### Requirement: Signed installers
The macOS installers SHALL be signed with a Developer ID and notarized, Windows installers Authenticode-signed, and `.deb` and AppImage files shipped with detached GPG signatures. Update files are always signed with the Tauri updater key. Every installer SHALL be listed in `SHA256SUMS`. The GPG public key is shown on the Desktop app page (web-frontend).

#### Scenario: Verify a Linux installer
- **WHEN** a user checks the arm64 AppImage against its detached signature with the published GPG public key
- **THEN** the signature verifies and the file's SHA-256 matches its line in `SHA256SUMS`

#### Scenario: Notarized macOS installer
- **WHEN** the 0.9.0 `.dmg` is checked with `spctl --assess`
- **THEN** it is accepted as notarized

### Requirement: Signing only when the secret exists
Each installer signing step SHALL run only when its secret exists in the release environment; without it the release builds that part unsigned (macOS: ad-hoc signed bundle) and the release title and notes SHALL say "unsigned" for it. Every macOS build, signed or not, MUST pass `codesign --verify --deep --strict`.

#### Scenario: No Apple or Windows signing secret
- **WHEN** a release is built while the release environment holds no Apple and no Windows signing secret
- **THEN** the release is published with ad-hoc signed macOS apps and unsigned Windows installers, its title ends with "(unsigned)" and its notes name each unsigned platform

### Requirement: Signing keys only in the release workflow
All signing keys (cosign, Apple, Windows, GPG, Tauri updater) SHALL be held in the CI secret store of the protected `release` environment (deployment limited to `v*` tags) and MUST be available only to the release workflow, never to the push or pull request CI workflow. The Tauri updater public key is committed in the app configuration.

#### Scenario: Pull request workflow
- **WHEN** a pull request workflow runs
- **THEN** none of the signing secrets are present in its environment

### Requirement: Dependency audit before release
The release workflow SHALL run `uv` audit for Python, `cargo audit` for the desktop app and `npm audit` for TypeScript, and MUST fail when any reports a high or critical vulnerability.

#### Scenario: Critical advisory
- **WHEN** `npm audit` reports one critical vulnerability on the release tag
- **THEN** the release workflow fails and nothing is published

### Requirement: Installers shipped as an image
The release files SHALL be published as a `keyconnect-installers` image based on a minimal image with `cp`, holding the installers, update files with their `.sig` files, detached GPG signatures, `SHA256SUMS` and the GPG public key. On deploy `installers-init` SHALL replace that version's directory in the `downloads` volume with this full set.

#### Scenario: Update brings new installers
- **WHEN** an operator updates the stack to version 0.9.0
- **THEN** the 0.9.0 directory of the `downloads` volume holds exactly the 0.9.0 file set after `installers-init` exits

#### Scenario: Stale file replaced
- **WHEN** the 0.9.0 directory already holds a file that is not in the 0.9.0 image
- **THEN** after `installers-init` exits that file is gone

### Requirement: Installers served only to signed-in users
keyconnect-api SHALL serve installers on the Desktop app page only to signed-in users, through short-lived signed URLs under `/downloads/<version>/`. Update files are a separate public set under `/updates/<version>/` (Public update manifest and artifacts). Session and URL rules are defined by web-security.

#### Scenario: Signed-in download
- **WHEN** a signed-in user downloads the macOS installer
- **THEN** the file is delivered through a short-lived signed URL under `/downloads/0.9.0/`

#### Scenario: Installer path without a signature
- **WHEN** a client without a session requests `/downloads/0.9.0/` plus the .dmg file name with no `sig`
- **THEN** the download is refused

#### Scenario: Expired download link
- **WHEN** a signed download URL is used after it expired
- **THEN** the download is refused

### Requirement: Signed installer URL lifetime
A signed installer URL SHALL be valid for 5 minutes and MUST be used with a valid session. A URL past its expiry, or opened without a session, MUST be refused with HTTP 401 or 403.

#### Scenario: Expiry boundary
- **WHEN** a signed-in user opens a signed URL 4 minutes 59 seconds and another 5 minutes 1 second after it was issued
- **THEN** the first download succeeds and the second is refused

#### Scenario: Signed URL without a session
- **WHEN** a valid, unexpired signed URL is opened in a browser with no session
- **THEN** the download is refused with HTTP 401 or 403

### Requirement: Public update manifest and artifacts
keyconnect-api SHALL build the app update manifest at runtime with absolute URLs to its own host and serve it and the signed update files (macOS `.app.tar.gz` per architecture, Windows NSIS Setup.exe, AppImage, each with its `.sig`) at stable public URLs under `/updates/<version>/` without authentication. Their protection is the Tauri signature of each update file, which the app verifies against its built-in public key (desktop-client).

#### Scenario: Server updated to a newer version
- **WHEN** the server is updated from 0.9.0 to 0.9.1 and an app at 0.9.0 checks for updates without a session
- **THEN** the manifest and the 0.9.1 update file are served and the app installs 0.9.1 after verifying its signature

#### Scenario: Manifest points at its own server
- **WHEN** an app connected to `keyconnect.example.com` requests the update manifest
- **THEN** every update file URL in it starts with `https://keyconnect.example.com/updates/`

#### Scenario: Tampered update file
- **WHEN** an update file's Tauri signature does not verify
- **THEN** the app does not install the update

### Requirement: API version and minimum app version
Every keyconnect-api response SHALL carry `X-KeyConnect-API: <major.minor>`. The public `/api/public/config` SHALL return the Keycloak issuer, client ids, `minAppVersion`, API version and feature flags without authentication. The app sends `X-KeyConnect-App: <version>` on every `/api/app/*` call; a call whose version is below `minAppVersion` SHALL get HTTP 426 with the update info. The update manifest and update files MUST never answer 426. App handling is defined by desktop-client.

#### Scenario: Public config
- **WHEN** a client without a session requests `GET https://<domain>/api/public/config`
- **THEN** the response has HTTP 200, carries `X-KeyConnect-API` and a body with issuer, client ids, `minAppVersion`, API version and feature flags

#### Scenario: App below the minimum version
- **WHEN** an app sends `X-KeyConnect-App: 0.9.0` on `GET /api/app/accounts` and `minAppVersion` is 0.10.0
- **THEN** the response is HTTP 426 with the update info and no account data

#### Scenario: Old app fetches an update
- **WHEN** an app at 0.9.0 requests the update manifest and `minAppVersion` is 0.10.0
- **THEN** the manifest is served with HTTP 200

### Requirement: App version header rules
An `/api/app/*` call with a missing or malformed `X-KeyConnect-App` SHALL get HTTP 426 with the update info. Versions SHALL compare by semver, with a pre-release lower than its release (1.0.0-rc.1 is lower than 1.0.0).

#### Scenario: Header missing
- **WHEN** a call to `GET /api/app/accounts` carries no `X-KeyConnect-App`
- **THEN** the response is HTTP 426 with the update info

#### Scenario: Pre-release below minimum
- **WHEN** an app sends `X-KeyConnect-App: 1.0.0-rc.1` and `minAppVersion` is 1.0.0
- **THEN** the response is HTTP 426

### Requirement: LiteLLM updates arrive as tested pull requests
A maintainer SHALL move the LiteLLM digest by hand while preparing a release, in a pull request. Before the release tag the maintainer MUST run the release dry run on that branch (recorded-fixture conformance and every stack test). The tag runs the recorded suite again before it builds images and installers.

#### Scenario: Conformance passes
- **WHEN** the pull request carries a new LiteLLM digest and the dry run passes
- **THEN** the next release tag ships that digest

#### Scenario: Conformance fails
- **WHEN** a suite fails on that digest
- **THEN** it is not merged with that digest

### Requirement: Deploy after release
Deployment SHALL follow the release and is manual: an operator deploys a published release with the deployment script from the release's server bundle (`upgrade` per node with the deployment's own setup, health check and `verify`, rollback), after verifying the cosign signature of every release image by digest. No workflow deploys.

#### Scenario: Release succeeded
- **WHEN** the release run for 0.9.0 succeeds
- **THEN** nothing is deployed until an operator runs the deployment script for 0.9.0

#### Scenario: Release failed
- **WHEN** the release run for 0.9.0 fails
- **THEN** there is no 0.9.0 release to deploy

### Requirement: Operator updates by version bump
The operator SHALL update by changing `KEYCONNECT_VERSION` and running the deployment script's `upgrade` with their setup, the documented upgrade command. The version can be changed by a Renovate pull request in their deployment repository or by hand. `upgrade` verifies cosign signatures, takes a backup, pulls, restarts and runs `verify`. KeyConnect has no admin updates page.

#### Scenario: New version applied
- **WHEN** `KEYCONNECT_VERSION` is changed to 0.9.1 and the deployment script's `upgrade` runs
- **THEN** a new backup exists, every service runs the 0.9.1 images and `verify` passes

### Requirement: Rollback guarded by backups
The deployment script's `upgrade` SHALL take a Postgres backup before every upgrade. CI SHALL compare two things between releases:
- LiteLLM Prisma migrations between the old and new digest;
- the Keycloak and Postgres major versions.

If a LiteLLM migration is destructive or a Keycloak or Postgres major changes, the release notes MUST mark rollback as "restore the pre-upgrade backup" instead of a version revert, with the reason in plain words; the SQL lines go to the build log only.

#### Scenario: Plain rollback
- **WHEN** 0.9.1 has no destructive LiteLLM migration and the operator sets `KEYCONNECT_VERSION` back to 0.9.0 and runs the deployment script's `upgrade`
- **THEN** every service runs the 0.9.0 images healthy

#### Scenario: Destructive LiteLLM migration
- **WHEN** CI finds a LiteLLM migration that drops a column between the two digests
- **THEN** the release notes say rollback requires restoring the pre-upgrade backup

#### Scenario: Keycloak major change
- **WHEN** release 0.10.0 moves Keycloak from major 25 to major 26
- **THEN** the release notes say a rollback to 0.9.x requires restoring the pre-upgrade backup

### Requirement: Secrets outside images
Secrets SHALL come from `.env` or Docker secrets at runtime. No published image MUST contain secrets.

#### Scenario: Image inspection
- **WHEN** a published image's layers and environment are inspected
- **THEN** they contain no provider credentials, client secrets, database passwords or signing keys

### Requirement: Health checks and logs
Every long-running service SHALL have a health check and SHALL write its logs to stdout. This holds whether it is defined by an example or by the operator's own module. `/healthz` on keyconnect-api SHALL be public and reveal no data beyond status. Health checks SHALL run every 10 seconds with 3 retries, so a service that stops answering is unhealthy within 30 seconds.

#### Scenario: Unhealthy service
- **WHEN** a service stops answering its health check
- **THEN** the deployment script's `status` reports it as unhealthy within 30 seconds

### Requirement: Proxy access logs redact query strings
The edge's access and error logs SHALL omit query strings, so signed-URL signatures, OAuth codes and `state` values never reach a log, whatever proxy implements the edge.

#### Scenario: Signed download logged
- **WHEN** a user downloads an installer through `/downloads/0.9.0/app.dmg?sig=abc123&exp=1700000000`
- **THEN** no edge log line contains `sig=abc123`

### Requirement: Encrypted nightly backups
The `backup` service SHALL write an encrypted dump of the LiteLLM, KeyConnect and Keycloak databases every night to a mounted backup path, keeping 14 daily and 8 weekly dumps; the weekly dump kept is the first successful dump of each ISO week (UTC). The encryption key and the `.env` secrets MUST be backed up separately, as documented in the operator guide.

#### Scenario: Nightly dump
- **WHEN** a night passes with the stack running
- **THEN** the backup path contains a new encrypted dump of the LiteLLM, KeyConnect and Keycloak databases

#### Scenario: Retention
- **WHEN** the stack has run for 120 days
- **THEN** the backup path holds 14 daily and 8 weekly dumps and no older ones

#### Scenario: Weekly dump choice
- **WHEN** the Monday dump of an ISO week failed and the Tuesday dump succeeded
- **THEN** the Tuesday dump is kept as that week's weekly dump

### Requirement: Backup failure alert
A failed backup SHALL raise an operator alert on the configured operator alert webhook.

#### Scenario: Backup path full
- **WHEN** the nightly dump fails because the backup path is full
- **THEN** the operator webhook receives a backup failure alert that night

### Requirement: Monthly restore drill
A maintainer SHALL run a restore drill every month: deploy a test stack with the deployment script, make a dump with its backup module, restore it into a throwaway copy of the setup (`ops/deploy/restore-check.sh`) and run the startup smoke test against it.

#### Scenario: Drill
- **WHEN** the monthly restore drill runs
- **THEN** a throwaway copy starts from the dump and the smoke test passes, or the maintainer opens an issue for the failure

### Requirement: Operator restore check
The release bundle SHALL ship `restore-check.sh`, which restores the operator's latest backup into a throwaway copy of the operator's setup (the setup's own images and settings, its own project and volumes, no network egress, no edge and no backup service), runs the startup smoke test and reports pass or fail. A setup without the bundled Postgres and backup modules SHALL be refused with a message naming them.

#### Scenario: Operator checks a backup
- **WHEN** the operator runs `restore-check.sh` with the backup path, the encryption key and the setup file
- **THEN** the script reports pass when the throwaway copy starts healthy from the latest dump and removes the throwaway copy

#### Scenario: External Postgres
- **WHEN** the setup uses the operator's own Postgres (no postgres module)
- **THEN** the script exits non-zero, says the restore goes to the operator's Postgres with their tools, and starts nothing

### Requirement: pi package published to npm
A version tag release SHALL publish `client/pi-provider` to npm as `@blackbelt-technology/pi-keyconnect` with the release version, after the GitHub release is published and before any branch moves. It SHALL publish from the protected `release` environment through npm trusted publishing (GitHub OIDC), with no npm token in the repository or workflow.

#### Scenario: First publish
- **WHEN** the package does not exist on npm yet
- **THEN** the scope owner publishes a bootstrap pre-release by hand and adds the trusted publisher before the first release tag A re-run SHALL skip a version already on npm, and a dry run SHALL publish nothing.

#### Scenario: Tarball contents
- **WHEN** the package is packed for publishing
- **THEN** the tarball holds only the files `package.json` declares

#### Scenario: Stable release
- **WHEN** `v0.3.0` is released
- **THEN** `@blackbelt-technology/pi-keyconnect@0.3.0` is on npm with dist-tag `latest`

#### Scenario: Pre-release
- **WHEN** `v0.3.0-rc.1` is released
- **THEN** `@blackbelt-technology/pi-keyconnect@0.3.0-rc.1` is on npm with dist-tag `next`, and `latest` is unchanged

#### Scenario: Re-run after a later failure
- **WHEN** a release run is re-run after the npm publish of its version succeeded
- **THEN** the npm job skips the publish and succeeds

#### Scenario: npm publish fails
- **WHEN** the npm publish fails
- **THEN** the run fails and `master` and `develop` do not move

#### Scenario: Dry run
- **WHEN** the release workflow runs as a dry run
- **THEN** `npm publish --dry-run` lists the tarball contents and nothing is published

### Requirement: Realm allows sign-up without mail
The shipped realm SHALL allow self-registration without a confirmation mail and without a password reset by mail (SMTP is optional), and SHALL define no KeyConnect roles, no group
attributes and no `kc-sync` client. The `kc-sessions` service account SHALL hold only `manage-users`, `view-users`
and `view-events` (the admin sign-in failure alert reads stored `LOGIN_ERROR` events).

#### Scenario: Fresh realm
- **WHEN** a fresh stack imports the realm export
- **THEN** registration is on, email verification and password reset by mail are off, no `keyconnect-admin` or `keyconnect-group-admin` role exists, and no `kc-sync` client exists

#### Scenario: Upgraded realm
- **WHEN** `realm-sync` applies the new realm file to a 0.4.0 realm after the one-time import
- **THEN** the old roles and `kc-sync` are gone and every user and credential is unchanged

### Requirement: A failed start says why
keyconnect-api refusing a wrong settings file SHALL log the mistakes as its last lines, with no traceback, and SHALL NOT
start its reconcile before the file is read. `deploy.sh` SHALL print the last error lines of a module that does not become healthy.
`deploy.sh up` SHALL start a container that failed before afresh, so neither its old state nor its old log is judged. A YAML
mistake SHALL name the line and the reason, without the file's values.

#### Scenario: Mistake in seed.yaml
- **WHEN** an operator runs `deploy.sh up` with a sharing limit of 500 in `seed.yaml`
- **THEN** the command fails and its output names the file and the field

#### Scenario: Corrected seed.yaml
- **WHEN** the operator corrects the file and runs `deploy.sh up` again while the old container still restarts
- **THEN** this first run succeeds

#### Scenario: YAML mistake
- **WHEN** line 5 follows a brace that was opened on line 4 and never closed
- **THEN** the output says "line 5: not valid YAML", why, and "check from line 4 on"

### Requirement: Settings file seeds a new server
A new server SHALL take its settings from `seed.yaml` in the setup's config folder (`KEYCONNECT_CONFIG_DIR`), so nobody sets it
up by hand in the admin site. Without that file it SHALL use the default file in the image. The admin site and web client
SHALL have no page or button for it.

#### Scenario: New server with a file
- **WHEN** an operator writes groups "platform" and "design" with their rules in `seed.yaml` and runs `deploy.sh up` on a new server
- **THEN** both groups exist with these rules before the first sign-in, and "Welcome to KeyConnect" only asks the first admin which group is theirs

#### Scenario: No file
- **WHEN** an operator starts a new server without a `seed.yaml`
- **THEN** it starts with the default file from the image, and the first admin creates the first group

### Requirement: What the settings file holds
The file SHALL hold the invite link maximum, groups with their sharing rules, model short names and timeouts, and API-key
providers shared with all groups. Every deployment example, except the two for tests and staging, SHALL ship an editable copy with a comment on each field.

#### Scenario: Copied example
- **WHEN** an operator copies the `single-host` example
- **THEN** `config/seed.yaml` is there, every field has a comment, and it starts a server without being edited

### Requirement: Seed runs once and never overwrites
Until the server has its first group, each start SHALL read the file and apply it when it changed since it was last applied, in one
database transaction, by exactly one keyconnect-api replica, with one audit row "Settings loaded from file". An unchanged file SHALL
NOT be applied again. Once a group exists or existed, starts SHALL ignore the file and log that they did.

#### Scenario: First start with an unedited file
- **WHEN** an operator starts a new server with the shipped `seed.yaml`, then writes two groups into it and restarts before anyone made a group
- **THEN** both groups exist

#### Scenario: Restart after an admin's change
- **WHEN** an admin changes "platform"'s highest limit from 70% to 80% and the server restarts with `seed.yaml` still saying 70%
- **THEN** the limit stays 80%

#### Scenario: Upgrade of a running server
- **WHEN** a server with groups is upgraded to the first release with seeding
- **THEN** nothing changes and the log says the settings file was ignored because the server is already set up

### Requirement: A wrong settings file stops the first start
The file SHALL be checked completely before anything is written, with the same rules as the admin site. An unknown field, a wrong
value or a missing key file SHALL stop the first start with the field's path and the reason, and leave the database unchanged.

#### Scenario: Limit out of range
- **WHEN** `groups[0].rules.defaultLimit` is 90 and `highestLimit` is 70
- **THEN** keyconnect-api does not start, its log names `groups[0].rules.defaultLimit` and the allowed range, and no group exists

### Requirement: Settings file holds no secrets
`seed.yaml` SHALL NOT accept a key, password or token as a value. A shared provider SHALL name a `keyFile` in the same folder; a path
outside the folder SHALL be refused. Keys SHALL NOT appear in logs, errors or the audit log.

#### Scenario: Shared provider from the file
- **WHEN** `seed.yaml` lists DeepSeek with `keyFile: deepseek.key` and a weekly budget of 100 USD
- **THEN** the provider is connected for all groups with that budget, stored encrypted, once LiteLLM is reachable

#### Scenario: Key pasted into the file
- **WHEN** a provider entry has the field `key`
- **THEN** the first start stops with "put the key in a file and name it in keyFile" and does not print the value

### Requirement: Operator writes the settings file from a running server
`jobs settings-export` in a keyconnect-api container SHALL print the running server's settings as a `seed.yaml`, with the names of the
key files to provide and without people, accounts, keys or usage.

#### Scenario: Second server with the same settings
- **WHEN** the operator runs the export on one server and uses the file on a new one with the named key files
- **THEN** the new server has the same groups, rules, short names, timeouts and shared providers

### Requirement: Moving to new hardware is documented
The docs site SHALL have a page "Move to a new server", linked from the README, with two ways: a full copy (backup, `.env`, backup key and
setup folder; people keep their sign-in, keys and accounts) and settings only (`seed.yaml`), and a table of what each keeps.
It SHALL also say what a new server on the operator's own Postgres needs: all three databases, the same `.env`, public URL and release or newer.

#### Scenario: Full copy
- **WHEN** an operator follows the full copy steps on new hardware with the same public URL
- **THEN** people sign in with their existing passkeys and passwords, and API keys and connected accounts work unchanged

#### Scenario: Own databases
- **WHEN** an operator reads how to start a new server on databases that already hold a server's data
- **THEN** the page says that the same `.env` is needed, that `seed.yaml` is ignored, and to stop the old server first

### Requirement: Declared minimum rollback version
The repository SHALL declare, in one file, the oldest release whose keyconnect-api runs on this release's schema. CI MUST fail when it is not declared. A previous release below it MUST NOT be started on the new schema, and the release notes MUST say that rollback is a restore of the pre-upgrade backup.

#### Scenario: Upgrade from a release below the floor
- **WHEN** the previous release is 0.4.0 and the declared minimum is 0.5.0
- **THEN** the previous-release check is skipped with a notice and the release notes say "restore the pre-upgrade backup"

### Requirement: Live conformance accounts, secrets and flakes
The live conformance suite SHALL use dedicated low-tier subscription test accounts and API key test accounts with a monthly spend cap. Its secrets SHALL stay with the maintainers who run it locally and MUST NOT be stored in any workflow or repository secret. A failing live test SHALL be retried twice before it counts as failed. During a provider outage a maintainer MAY merge a LiteLLM bump anyway; the release notes MUST name the failing provider.

#### Scenario: LiteLLM update pull request
- **WHEN** a maintainer opens a pull request with a new LiteLLM digest
- **THEN** no live test runs in any workflow and no live account secret is present; the pull request waits until a maintainer has run the live suite locally

#### Scenario: Flaky test
- **WHEN** a live test fails once and passes on the first retry
- **THEN** the test counts as passed

#### Scenario: Provider outage merge
- **WHEN** a maintainer merges a LiteLLM bump while a provider's live tests fail
- **THEN** the next release notes name the failing provider

### Requirement: LiteLLM runs without root
The LiteLLM service of every shipped setup SHALL run as a user without root rights. A server installed with an earlier release SHALL upgrade to it with the documented commands, without a manual change to its volumes.

#### Scenario: Upgrade from 0.5.1
- **WHEN** an operator upgrades a 0.5.1 server whose `model-map` volume belongs to root
- **THEN** every service starts, `verify` passes, and accounts, keys and model settings are unchanged

#### Scenario: Roll back
- **WHEN** the operator tries to go back to 0.5.1 after the upgrade without restoring the backup
- **THEN** keyconnect-api 0.5.1 is not a supported target (minimum rollback version 0.5.2), and restoring the backup the upgrade took brings 0.5.1 back with its data
