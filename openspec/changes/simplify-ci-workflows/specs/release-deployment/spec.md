## MODIFIED Requirements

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

### Requirement: Signing keys only in the release workflow
All signing keys (cosign, Apple, Windows, GPG, Tauri updater) SHALL be held in the CI secret store of the protected `release` environment (deployment limited to `v*` tags) and MUST be available only to the release workflow, never to the push or pull request CI workflow. The Tauri updater public key is committed in the app configuration.

#### Scenario: Pull request workflow
- **WHEN** a pull request workflow runs
- **THEN** none of the signing secrets are present in its environment

### Requirement: LiteLLM updates arrive as tested pull requests
In the project repository Renovate SHALL track LiteLLM `main-stable` and open a pull request pinning the new image digest. Before merge a maintainer MUST run the release dry run on that pull request's branch (recorded-fixture conformance and every stack test) and the live conformance suite locally (protocol-conformance). Merging is followed by a release tag, which runs the recorded suite again before it builds images and installers.

#### Scenario: Conformance passes
- **WHEN** Renovate opens a pull request with a new LiteLLM digest and both suites pass
- **THEN** a maintainer can merge it and the next release tag ships that digest

#### Scenario: Conformance fails
- **WHEN** the recorded or live conformance suite fails on that digest
- **THEN** the maintainer does not merge the pull request and the pinned digest is unchanged

### Requirement: Live conformance test accounts and flakes
The live conformance suite SHALL use dedicated low-tier subscription test accounts and API key test accounts with a monthly spend cap. Its secrets SHALL stay with the maintainers who run it locally and MUST NOT be stored in any workflow or repository secret. A failing live test SHALL be retried twice before it counts as failed. During a provider outage a maintainer MAY merge a LiteLLM bump anyway; the release notes MUST name the failing provider.

#### Scenario: Renovate pull request waits for approval
- **WHEN** Renovate opens a pull request with a new LiteLLM digest
- **THEN** no live test runs in any workflow and no live account secret is present; the pull request waits until a maintainer has run the live suite locally

#### Scenario: Flaky test
- **WHEN** a live test fails once and passes on the first retry
- **THEN** the test counts as passed

#### Scenario: Provider outage merge
- **WHEN** a maintainer merges a LiteLLM bump while a provider's live tests fail
- **THEN** the next release notes name the failing provider

### Requirement: Deploy after release
Deployment SHALL follow the release and is manual: an operator deploys a published release with the deployment script from the release's server bundle (`upgrade` per node with the deployment's own setup, health check and `verify`, rollback), after verifying the cosign signature of every release image by digest. No workflow deploys.

#### Scenario: Release succeeded
- **WHEN** the release run for 0.9.0 succeeds
- **THEN** nothing is deployed until an operator runs the deployment script for 0.9.0

#### Scenario: Release failed
- **WHEN** the release run for 0.9.0 fails
- **THEN** there is no 0.9.0 release to deploy

### Requirement: Monthly restore drill
A maintainer SHALL run a restore drill every month: deploy a test stack with the deployment script, make a dump with its backup module, restore it into a throwaway copy of the setup (`ops/deploy/restore-check.sh`) and run the startup smoke test against it.

#### Scenario: Drill
- **WHEN** the monthly restore drill runs
- **THEN** a throwaway copy starts from the dump and the smoke test passes, or the maintainer opens an issue for the failure

## REMOVED Requirements

### Requirement: On-demand and nightly desktop builds
**Reason**: Only push CI and the release workflow remain; desktop installers are built and install-tested by the release (and its dry run on any branch).
**Migration**: Run the release workflow by hand with `dry_run` true on the branch; its desktop artifacts are the test build.
