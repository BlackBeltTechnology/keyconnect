# Spec Delta

## ADDED Requirements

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
