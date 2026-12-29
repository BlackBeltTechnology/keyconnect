## MODIFIED Requirements

### Requirement: Dependency audit before release
The release workflow SHALL run `uv` audit for Python, `cargo audit` for the desktop app and `npm audit` for TypeScript, and MUST fail when any reports a high or critical vulnerability. The only exception is an advisory listed in the gate with its package version and reason, for which no fixed release exists; the gate MUST print each excepted finding and MUST fail again once the advisory names a fixed version.

#### Scenario: Critical advisory
- **WHEN** `npm audit` reports one critical vulnerability on the release tag
- **THEN** the release workflow fails and nothing is published

#### Scenario: Excepted advisory gets a fix
- **WHEN** an advisory listed in the gate names a fixed version
- **THEN** the release workflow fails until the package is upgraded

## ADDED Requirements

### Requirement: Declared minimum rollback version
The repository SHALL declare, in one file, the oldest release whose keyconnect-api runs on this release's schema. CI MUST fail when it is not declared. A previous release below it MUST NOT be started on the new schema, and the release notes MUST say that rollback is a restore of the pre-upgrade backup.

#### Scenario: Upgrade from a release below the floor
- **WHEN** the previous release is 0.4.0 and the declared minimum is 0.5.0
- **THEN** the previous-release check is skipped with a notice and the release notes say "restore the pre-upgrade backup"
