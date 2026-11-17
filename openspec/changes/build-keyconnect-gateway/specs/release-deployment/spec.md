# release-deployment Specification

## Purpose
Defines the single Docker Compose stack KeyConnect runs on, the CI release of signed images and signed installers per version, how the server serves installers and app updates, and the health checks and backups that keep it running.

## ADDED Requirements

### Requirement: One Docker Compose stack
KeyConnect SHALL deploy as one Docker Compose stack configured by one `.env` with a pinned `KEYCONNECT_VERSION`, containing: Caddy proxy, LiteLLM with the plugin, keyconnect-api, Keycloak with the KeyConnect login theme pre-built, Postgres, Redis, Prometheus and Grafana. The host and domain SHALL be configurable in `.env`; nothing ships with a fixed domain.

#### Scenario: Fresh deployment
- **WHEN** an operator fills in `.env` and runs `docker compose up -d`
- **THEN** all eight services start at the version set in `KEYCONNECT_VERSION`

#### Scenario: Operator-chosen domain
- **WHEN** the operator sets the domain in `.env` to `keyconnect.example.com`
- **THEN** the stack serves KeyConnect at `https://keyconnect.example.com` without rebuilding any image

### Requirement: Proxy routing and TLS
The Caddy proxy SHALL obtain TLS certificates automatically and route `/v1` to LiteLLM, `/api` and `/` (the web frontend) to keyconnect-api, `/auth` to Keycloak and `/metrics` to Grafana behind the auth proxy. The LiteLLM admin site's own subdomain is defined by `litellm-admin`.

#### Scenario: Path routing
- **WHEN** a client requests `https://<server>/v1/models`, `https://<server>/api/...`, `https://<server>/auth/...` and `https://<server>/metrics`
- **THEN** they are answered by LiteLLM, keyconnect-api, Keycloak and Grafana respectively, all over TLS

#### Scenario: Metrics need a session
- **WHEN** a request to `/metrics` has no valid session
- **THEN** it does not reach Grafana

### Requirement: Separate databases and shared routing state
Postgres SHALL hold separate databases for LiteLLM, KeyConnect and Keycloak. Redis SHALL hold LiteLLM routing state across workers and rate limit counters.

#### Scenario: Database isolation
- **WHEN** the stack is running
- **THEN** LiteLLM, keyconnect-api and Keycloak each connect to their own Postgres database

### Requirement: Migrations before start
A one-shot `migrate` job SHALL run schema migrations and finish successfully before the services that use those schemas start.

#### Scenario: Upgrade with a schema change
- **WHEN** a new version with a schema migration is deployed
- **THEN** the migration completes before keyconnect-api starts on the new version

#### Scenario: Migration fails
- **WHEN** the migration job fails
- **THEN** the dependent services do not start on the new version

### Requirement: Versioned release from CI
On a version tag CI SHALL build multi-arch (amd64 and arm64) images, the desktop installers, a `SHA256SUMS` file and the signed app update manifest, all with the same version, and publish them to the registry. Installers MUST be built in CI, never on the server.

#### Scenario: Tag v0.9.0
- **WHEN** the tag for version 0.9.0 is pushed
- **THEN** the registry holds amd64 and arm64 images for 0.9.0, the 0.9.0 installers, `SHA256SUMS` and a signed update manifest for 0.9.0

### Requirement: Installers per platform
CI SHALL build on native runners: macOS universal `.dmg` signed and notarized; Windows `.msi` for x64 and ARM64, signed; Linux AppImage, `.deb` and `.rpm`. Installers MUST NOT contain a server address, domain or group, so the same files serve every deployment.

#### Scenario: Installer set for a release
- **WHEN** release 0.9.0 is built
- **THEN** it contains `KeyConnect-0.9.0-universal.dmg`, `KeyConnect-0.9.0-x64.msi`, `KeyConnect-0.9.0-arm64.msi`, `KeyConnect-0.9.0-x86_64.AppImage`, `keyconnect_0.9.0_amd64.deb` and `keyconnect-0.9.0.x86_64.rpm`

#### Scenario: Generic installer
- **WHEN** the same installer file is downloaded from two different KeyConnect servers
- **THEN** the files are byte-identical and contain no server address or group

### Requirement: Signed artifacts
Every published image SHALL be signed with cosign, macOS and Windows installers SHALL carry OS code signatures, and every installer SHALL be listed in `SHA256SUMS`.

#### Scenario: Verify a release
- **WHEN** an operator verifies a published image signature and an installer checksum
- **THEN** the cosign signature verifies against the KeyConnect signing identity
- **AND** the installer's SHA-256 matches its line in `SHA256SUMS`

### Requirement: Installers shipped as an image
The installers SHALL be published as a `keyconnect-installers` scratch image holding only the files. On deploy an init step SHALL copy them into the `downloads` volume served by keyconnect-api.

#### Scenario: Update brings new installers
- **WHEN** an operator updates the stack to version 0.9.0
- **THEN** the `downloads` volume holds the 0.9.0 installers after the init step

### Requirement: Installers served only to signed-in users
keyconnect-api SHALL serve installers only to signed-in users, through short-lived signed URLs. Session and URL rules are defined by `web-security`.

#### Scenario: Signed-in download
- **WHEN** a signed-in user downloads the macOS installer
- **THEN** the file is delivered through a short-lived signed URL

#### Scenario: Expired download link
- **WHEN** a signed download URL is used after it expired
- **THEN** the download is refused

### Requirement: App self-update from its own server
keyconnect-api SHALL serve the signed update manifest so installed apps update from the server they are connected to. The app MUST install an update only if the manifest signature verifies. The server SHALL report the minimum app version it accepts.

#### Scenario: Server updated to a newer version
- **WHEN** the server is updated from 0.9.0 to 0.9.1 and an app at 0.9.0 checks for updates
- **THEN** the app downloads 0.9.1 from that server and installs it after verifying the manifest signature

#### Scenario: Tampered manifest
- **WHEN** the update manifest signature does not verify
- **THEN** the app does not install the update

#### Scenario: Minimum app version
- **WHEN** the app asks the server for its version information
- **THEN** the response includes the minimum app version the server accepts

### Requirement: Updates arrive as pull requests
A new KeyConnect version SHALL arrive as a pull request from the daily Renovate scan that bumps `KEYCONNECT_VERSION`, merged only after CI passes. Rollback SHALL be a revert of that pull request. The merged version is applied with `docker compose pull && docker compose up -d`. KeyConnect has no admin updates page.

#### Scenario: New version merged
- **WHEN** Renovate opens a pull request bumping `KEYCONNECT_VERSION` to 0.9.1 and CI passes and a person merges it
- **THEN** running `docker compose pull && docker compose up -d` brings every service to 0.9.1

#### Scenario: CI fails on the bump
- **WHEN** CI fails on the Renovate pull request
- **THEN** the pull request is not merged and the running version is unchanged

#### Scenario: Roll back
- **WHEN** the merged bump is reverted and `docker compose pull && docker compose up -d` runs
- **THEN** every service runs the previous release's images

### Requirement: Secrets outside images
Secrets SHALL come from `.env` or Docker secrets at runtime. No published image MUST contain secrets.

#### Scenario: Image inspection
- **WHEN** a published image's layers and environment are inspected
- **THEN** they contain no provider credentials, client secrets, database passwords or signing keys

### Requirement: Health checks and logs
Every service SHALL have a health check and SHALL write its logs to stdout.

#### Scenario: Unhealthy service
- **WHEN** a service stops answering its health check
- **THEN** `docker compose ps` reports it as unhealthy

### Requirement: Nightly backups
The stack SHALL dump every Postgres database nightly to a mounted backup path.

#### Scenario: Nightly dump
- **WHEN** a night passes with the stack running
- **THEN** the backup path contains a new dump of the LiteLLM, KeyConnect and Keycloak databases
