## ADDED Requirements

### Requirement: Declared minimum rollback version
The repository SHALL declare, in one file, the oldest release whose keyconnect-api runs on this release's schema. CI MUST fail when it is not declared. A previous release below it MUST NOT be started on the new schema, and the release notes MUST say that rollback is a restore of the pre-upgrade backup.

#### Scenario: Upgrade from a release below the floor
- **WHEN** the previous release is 0.4.0 and the declared minimum is 0.5.0
- **THEN** the previous-release check is skipped with a notice and the release notes say "restore the pre-upgrade backup"
