## MODIFIED Requirements

### Requirement: Signed installers
The macOS installers SHALL be signed with a Developer ID and notarized, Windows installers Authenticode-signed, and `.deb` and AppImage files shipped with detached GPG signatures. A release on a version tag MUST NOT publish anything unless every macOS app in it is signed and notarized. Update files are always signed with the Tauri updater key. Every installer SHALL be listed in `SHA256SUMS`. The GPG public key is shown on the Desktop app page (web-frontend).

#### Scenario: Verify a Linux installer
- **WHEN** a user checks the arm64 AppImage against its detached signature with the published GPG public key
- **THEN** the signature verifies and the file's SHA-256 matches its line in `SHA256SUMS`

#### Scenario: Notarized macOS installer
- **WHEN** the app inside the 0.9.0 `.dmg` is checked with `spctl --assess`, for arm64 and for x64
- **THEN** it is accepted as notarized

#### Scenario: Apple refuses the app
- **WHEN** Apple's notary service rejects the app of a release, or the certificate has expired
- **THEN** the macOS build fails and no image, installer or npm package of that version is published

## ADDED Requirements

### Requirement: Apple signing secrets are mandatory
A release on a version tag SHALL fail before the macOS app is built when an Apple secret (certificate, certificate password, signing identity, Apple ID, app-specific password, team ID) is missing or empty. The error SHALL name each missing secret and MUST NOT print any secret value. A dry run has no signing secrets and builds ad-hoc signed macOS apps. Every macOS build, signed or not, MUST pass `codesign --verify --deep --strict`.

#### Scenario: An Apple secret is missing
- **WHEN** a version tag is pushed while the release environment has no `APPLE_PASSWORD`
- **THEN** both macOS builds fail before compiling with an error that names `APPLE_PASSWORD`
- **AND** no image, GitHub release or npm package is published, and `master` and `develop` do not move

#### Scenario: Re-run after adding the secret
- **WHEN** the missing secret is added and the failed jobs of that run are started again
- **THEN** the release continues from the same stamp commit without a new tag

#### Scenario: Dry run without secrets
- **WHEN** a dry run builds the macOS apps
- **THEN** it does not fail for missing Apple secrets and the apps are ad-hoc signed

### Requirement: Windows and Linux signing only when the secret exists
Each Windows and Linux installer signing step SHALL run only when its secret exists in the release environment. Without it the release builds that part unsigned, and the release title and notes SHALL say "unsigned" for it.

#### Scenario: No Windows signing secret
- **WHEN** a release is built while the release environment holds all Apple secrets and no Windows signing secret
- **THEN** the release is published with signed and notarized macOS apps and unsigned Windows installers, its title ends with "(unsigned)" and its notes name Windows as unsigned

## REMOVED Requirements

### Requirement: Signing only when the secret exists
**Reason**: it allowed a release with unsigned macOS apps when the Apple secrets were missing.
**Migration**: Apple signing is covered by "Apple signing secrets are mandatory", Windows and Linux by "Windows and Linux signing only when the secret exists". Maintainers need all six Apple secrets in the `release` environment before the next version tag.
