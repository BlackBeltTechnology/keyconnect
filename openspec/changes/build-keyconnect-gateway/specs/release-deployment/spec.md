# release-deployment Specification

## Purpose
Defines the single Docker Compose stack KeyConnect runs on, the CI release of signed images and signed installers per version, how the server serves installers and app updates, and the health checks and backups that keep it running.

## ADDED Requirements

### Requirement: One Docker Compose stack
KeyConnect SHALL deploy as one Docker Compose stack configured by one `.env` with a pinned `KEYCONNECT_VERSION`. Long-running services: `proxy` (Caddy), `litellm` (with the plugin), `keyconnect-api`, `keycloak` (KeyConnect login theme pre-built), `postgres`, `redis`. One-shot jobs: `migrate`, `model-map-init`, `installers-init`. Host and domain SHALL be set in `.env`; nothing ships with a fixed domain.

#### Scenario: Fresh deployment
- **WHEN** an operator fills in `.env` and runs `docker compose up -d`
- **THEN** `proxy`, `litellm`, `keyconnect-api`, `keycloak`, `postgres` and `redis` run healthy at the version set in `KEYCONNECT_VERSION`
- **AND** `migrate`, `model-map-init` and `installers-init` have exited with code 0

#### Scenario: Operator-chosen domain
- **WHEN** the operator sets the domain in `.env` to `keyconnect.example.com`
- **THEN** the stack serves KeyConnect at `https://keyconnect.example.com` without rebuilding any image

#### Scenario: No metrics tool in the stack
- **WHEN** the compose file is inspected
- **THEN** it defines no service other than the six long-running services and three one-shot jobs listed above

### Requirement: Three hosts with TLS
The proxy SHALL obtain TLS certificates automatically for three hosts: `<domain>` (web client, `/api`, `/auth`, `/v1`), `gateway.<domain>` (LiteLLM admin site, see litellm-admin) and `kcadmin.<domain>` (Keycloak admin console). On `<domain>` the path `/auth/admin` MUST be blocked.

#### Scenario: Keycloak admin console only on its host
- **WHEN** a client requests `https://<domain>/auth/admin/master/console/`
- **THEN** the proxy answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Certificates for every host
- **WHEN** the stack starts with domain `keyconnect.example.com`
- **THEN** `keyconnect.example.com`, `gateway.keyconnect.example.com` and `kcadmin.keyconnect.example.com` are served over valid TLS

### Requirement: Path routing on the main host
On `<domain>` the proxy SHALL route exactly `GET /v1/models` and `GET /v1/models/{id}` to keyconnect-api, every other `/v1/*` path to LiteLLM, `/auth` to Keycloak, and `/api` plus every web client path (including `/metrics` and `/metrics/*`) to keyconnect-api.

#### Scenario: Model list goes to keyconnect-api
- **WHEN** a client requests `GET https://<domain>/v1/models` and `GET https://<domain>/v1/models/anthropic/claude-sonnet-4-5`
- **THEN** both are answered by keyconnect-api

#### Scenario: Inference goes to LiteLLM
- **WHEN** a client requests `POST https://<domain>/v1/responses`
- **THEN** it is answered by LiteLLM

#### Scenario: Metrics pages go to keyconnect-api
- **WHEN** a signed-in user requests `https://<domain>/metrics/cost`
- **THEN** keyconnect-api answers with the web client

### Requirement: Management paths blocked on the main host
The proxy SHALL block LiteLLM management paths (`/key/*`, `/model/*`, `/team/*`, `/user/*`, `/reload/*`, `/config/*`, `/global/*`, `/spend/*` and every other non-inference path) on `<domain>`. keyconnect-api MUST reach LiteLLM management only on the internal compose network.

#### Scenario: Key management from outside
- **WHEN** a client requests `POST https://<domain>/key/generate` with a valid API key
- **THEN** the proxy answers HTTP 404 and the request does not reach LiteLLM

### Requirement: Auth gate on admin hosts
The proxy SHALL send every request to `gateway.<domain>` and `kcadmin.<domain>` through `forward_auth` to keyconnect-api `/internal/authz`, which allows it only with that host's own OIDC session cookie for a user with the `keyconnect-admin` role, MFA and a recent sign-in. LiteLLM UI login with a virtual key MUST be disabled.

#### Scenario: Member opens the gateway host
- **WHEN** a signed-in member without `keyconnect-admin` opens `https://gateway.<domain>/ui`
- **THEN** the auth gate refuses with HTTP 403 and the request does not reach LiteLLM

#### Scenario: Admin management call
- **WHEN** an admin with a valid `gateway.<domain>` session requests `GET https://gateway.<domain>/key/list`
- **THEN** the request reaches LiteLLM

### Requirement: Master key kept internal
The LiteLLM master key SHALL be set only in the environment of `litellm` and `keyconnect-api` and MUST never be written to any log.

#### Scenario: Log scan
- **WHEN** every container's logs from a full conformance run are searched for the master key value
- **THEN** no match is found

### Requirement: Separate databases
Postgres SHALL hold separate databases for LiteLLM, KeyConnect and Keycloak, each used only by its own service. keyconnect-api MAY read LiteLLM's spend logs read-only for the KPI API (usage-kpis).

#### Scenario: Database isolation
- **WHEN** the stack is running
- **THEN** LiteLLM, keyconnect-api and Keycloak each connect to their own Postgres database
- **AND** keyconnect-api's role on the LiteLLM database has only SELECT on the spend log tables

### Requirement: Shared routing state in Redis
Redis SHALL hold LiteLLM routing state and rate limit counters across replicas, and KeyConnect's live ledger under the `kc:` key namespace (gateway-runtime).

#### Scenario: Namespaces
- **WHEN** the Redis keys of a running stack are listed
- **THEN** every KeyConnect key starts with `kc:` and no LiteLLM key does

### Requirement: Migrations before start
The one-shot `migrate` job SHALL apply only the KeyConnect database schema and finish successfully before keyconnect-api starts. LiteLLM and Keycloak migrate their own databases at startup.

#### Scenario: Upgrade with a schema change
- **WHEN** a new version with a KeyConnect schema migration is deployed
- **THEN** the migration completes before keyconnect-api starts on the new version

#### Scenario: Migration fails
- **WHEN** the migration job fails
- **THEN** keyconnect-api does not start on the new version

### Requirement: Expand and contract migrations
KeyConnect migrations SHALL be expand and contract, so version N-1 of keyconnect-api runs correctly on schema N. Rollback SHALL be supported for one minor version.

#### Scenario: Previous version on new schema
- **WHEN** keyconnect-api 0.9.0 starts against a database migrated by 0.10.0
- **THEN** it starts healthy and the conformance smoke suite passes

### Requirement: Local model cost map
The `model-map-init` job SHALL extract `model_prices_and_context_window_backup.json` from the pinned LiteLLM image into a volume keyed by the LiteLLM digest. keyconnect-api serves the map with the catalog overlay at `LITELLM_MODEL_COST_MAP_URL` (gateway-runtime). LiteLLM MUST depend on keyconnect-api being healthy and refuse to start if the served map is absent, with no GitHub fallback.

#### Scenario: Map missing
- **WHEN** keyconnect-api serves no model cost map at `LITELLM_MODEL_COST_MAP_URL`
- **THEN** LiteLLM exits with an error and makes no request to GitHub

#### Scenario: New LiteLLM digest
- **WHEN** the stack is updated to a release with a different LiteLLM digest
- **THEN** `model-map-init` writes the map into a new volume path for that digest before LiteLLM starts

### Requirement: Versioned release from CI
On a release tag CI SHALL build multi-arch (amd64 and arm64) images, the desktop installers, a `SHA256SUMS` file and the signed app update manifest, all with the same version, and publish them to the registry. Installers MUST be built in CI, never on the server. File names are set by the release step.

#### Scenario: Tag v0.9.0
- **WHEN** the tag for version 0.9.0 is pushed
- **THEN** the registry holds amd64 and arm64 images for 0.9.0, the 0.9.0 installers, `SHA256SUMS` and a signed update manifest for 0.9.0

### Requirement: Installers per platform
CI SHALL build on native runners: a macOS universal `.dmg`; Windows `.msi` for x64 and ARM64; Linux AppImage, `.deb` and `.rpm` for both x86_64 and arm64. Installers MUST NOT contain a server address, domain or group, so the same files serve every deployment.

#### Scenario: Installer set for a release
- **WHEN** release 0.9.0 is built
- **THEN** it contains 1 macOS installer, 2 Windows installers and 6 Linux installers (AppImage, .deb, .rpm for x86_64 and arm64), each named with version 0.9.0

#### Scenario: Generic installer
- **WHEN** the same installer file is downloaded from two different KeyConnect servers
- **THEN** the files are byte-identical and contain no server address or group

### Requirement: Signed images
Every published image SHALL be signed with cosign, and the deploy step MUST verify the signature of every image before starting it.

#### Scenario: Unsigned image refused
- **WHEN** the deploy step pulls a `keyconnect-api` image whose cosign signature does not verify against the KeyConnect signing identity
- **THEN** the deploy stops and the running version is unchanged

### Requirement: Signed installers
The macOS installer SHALL be signed and notarized, Windows installers signed, `.rpm` files GPG-signed, and `.deb` and AppImage files shipped with detached GPG signatures. Every installer SHALL be listed in `SHA256SUMS`. The GPG public key is shown on the Desktop app page (web-frontend).

#### Scenario: Verify a Linux installer
- **WHEN** a user checks the arm64 AppImage against its detached signature with the published GPG public key
- **THEN** the signature verifies and the file's SHA-256 matches its line in `SHA256SUMS`

#### Scenario: Notarized macOS installer
- **WHEN** the 0.9.0 `.dmg` is checked with `spctl --assess`
- **THEN** it is accepted as notarized

### Requirement: Signing keys only in the release workflow
All signing keys (cosign, Apple, Windows, GPG, Tauri updater) SHALL be held in the CI secret store and MUST be available only to the release workflow, never to pull request or Renovate workflows.

#### Scenario: Pull request workflow
- **WHEN** a pull request workflow runs
- **THEN** none of the signing secrets are present in its environment

### Requirement: Dependency audit before release
The release workflow SHALL run `uv` audit for Python, `cargo audit` for the desktop app and `npm audit` for TypeScript, and MUST fail when any reports a high or critical vulnerability.

#### Scenario: Critical advisory
- **WHEN** `npm audit` reports one critical vulnerability on the release tag
- **THEN** the release workflow fails and nothing is published

### Requirement: Installers shipped as an image
The installers SHALL be published as a `keyconnect-installers` scratch image holding only the files. On deploy the `installers-init` job SHALL copy them into the `downloads` volume served by keyconnect-api.

#### Scenario: Update brings new installers
- **WHEN** an operator updates the stack to version 0.9.0
- **THEN** the `downloads` volume holds the 0.9.0 installers after `installers-init` exits

### Requirement: Installers served only to signed-in users
keyconnect-api SHALL serve installers on the Desktop app page only to signed-in users, through short-lived signed URLs. Session and URL rules are defined by web-security.

#### Scenario: Signed-in download
- **WHEN** a signed-in user downloads the macOS installer
- **THEN** the file is delivered through a short-lived signed URL

#### Scenario: Expired download link
- **WHEN** a signed download URL is used after it expired
- **THEN** the download is refused

### Requirement: Public update manifest and artifacts
keyconnect-api SHALL serve the signed app update manifest and the update artifacts at stable public URLs without authentication, so installed apps update from the server they are connected to. Their protection is the updater signature, which the app verifies (desktop-client).

#### Scenario: Server updated to a newer version
- **WHEN** the server is updated from 0.9.0 to 0.9.1 and an app at 0.9.0 checks for updates without a session
- **THEN** the manifest and the 0.9.1 artifact are served and the app installs 0.9.1 after verifying the signature

#### Scenario: Tampered manifest
- **WHEN** the update manifest signature does not verify
- **THEN** the app does not install the update

### Requirement: API version and minimum app version
Every keyconnect-api response SHALL carry `X-KeyConnect-API: <major.minor>`, and the server's version information SHALL include `minAppVersion`. Compatibility handling in the app is defined by desktop-client.

#### Scenario: Version information
- **WHEN** a client requests the server's version information
- **THEN** the response carries `X-KeyConnect-API` and a body with `minAppVersion`

### Requirement: LiteLLM updates arrive as tested pull requests
In the project repository Renovate SHALL track LiteLLM `main-stable` and open a pull request pinning the new image digest. CI MUST run recorded-fixture conformance and the live conformance suite (protocol-conformance) on that pull request before merge. Merging is followed by a release tag that builds images and installers.

#### Scenario: Conformance passes
- **WHEN** Renovate opens a pull request with a new LiteLLM digest and both suites pass
- **THEN** a maintainer can merge it and the next release tag ships that digest

#### Scenario: Conformance fails
- **WHEN** the live conformance suite fails on that pull request
- **THEN** the pull request cannot be merged and the pinned digest is unchanged

### Requirement: Live conformance test accounts and flakes
The live conformance suite SHALL use dedicated test provider accounts with a monthly spend cap. A failing live test SHALL be retried twice before it counts as failed. During a provider outage a maintainer MAY merge with the `provider-outage` label, which MUST be recorded in the release notes.

#### Scenario: Flaky test
- **WHEN** a live test fails once and passes on the first retry
- **THEN** the test counts as passed

#### Scenario: Provider outage merge
- **WHEN** a maintainer merges a failing pull request with the `provider-outage` label
- **THEN** the next release notes name the label and the failing provider

### Requirement: Operator updates by version bump
The operator SHALL update by changing `KEYCONNECT_VERSION` (by a Renovate pull request in their deployment repository or by hand) and running `docker compose pull && docker compose up -d`. KeyConnect has no admin updates page.

#### Scenario: New version applied
- **WHEN** `KEYCONNECT_VERSION` is changed to 0.9.1 and `docker compose pull && docker compose up -d` runs
- **THEN** every service runs the 0.9.1 images

### Requirement: Rollback guarded by backups
The stack SHALL take a Postgres backup before every upgrade. CI SHALL compare LiteLLM Prisma migrations between the old and new digest; if any is destructive, the release notes MUST mark rollback as "restore the pre-upgrade backup" instead of a version revert.

#### Scenario: Plain rollback
- **WHEN** 0.9.1 has no destructive LiteLLM migration and the operator sets `KEYCONNECT_VERSION` back to 0.9.0 and runs `docker compose pull && docker compose up -d`
- **THEN** every service runs the 0.9.0 images healthy

#### Scenario: Destructive LiteLLM migration
- **WHEN** CI finds a LiteLLM migration that drops a column between the two digests
- **THEN** the release notes say rollback requires restoring the pre-upgrade backup

### Requirement: Secrets outside images
Secrets SHALL come from `.env` or Docker secrets at runtime. No published image MUST contain secrets.

#### Scenario: Image inspection
- **WHEN** a published image's layers and environment are inspected
- **THEN** they contain no provider credentials, client secrets, database passwords or signing keys

### Requirement: Health checks and logs
Every long-running service SHALL have a health check and SHALL write its logs to stdout. `/healthz` on keyconnect-api SHALL be public and reveal no data beyond status.

#### Scenario: Unhealthy service
- **WHEN** a service stops answering its health check
- **THEN** `docker compose ps` reports it as unhealthy

### Requirement: Encrypted nightly backups
The stack SHALL write an encrypted dump of the LiteLLM, KeyConnect and Keycloak databases every night to a mounted backup path, keeping 14 daily and 8 weekly dumps. The encryption key and the `.env` secrets MUST be backed up separately, as documented in the operator guide.

#### Scenario: Nightly dump
- **WHEN** a night passes with the stack running
- **THEN** the backup path contains a new encrypted dump of the LiteLLM, KeyConnect and Keycloak databases

#### Scenario: Retention
- **WHEN** the stack has run for 120 days
- **THEN** the backup path holds 14 daily and 8 weekly dumps and no older ones

### Requirement: Backup failure alert
A failed backup SHALL raise an operator alert on the configured operator alert webhook.

#### Scenario: Backup path full
- **WHEN** the nightly dump fails because the backup path is full
- **THEN** the operator webhook receives a backup failure alert that night

### Requirement: Monthly restore drill
CI SHALL restore the latest backup into a fresh stack every month and run the startup smoke test against it.

#### Scenario: Drill
- **WHEN** the monthly restore drill runs
- **THEN** a fresh stack starts from the restored dumps and the smoke test passes, or the drill fails and alerts the maintainers
