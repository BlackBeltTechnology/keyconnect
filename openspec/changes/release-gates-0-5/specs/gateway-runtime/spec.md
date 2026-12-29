## MODIFIED Requirements

### Requirement: Rollback one minor version
Rollback SHALL be supported one minor version back, unless the release declares a newer minimum rollback version (release-deployment "Declared minimum rollback version"), in which case the backup is restored. KeyConnect migrations SHALL otherwise be expand/contract so version N-1 runs on schema N. A Postgres backup SHALL be taken nightly and before every upgrade. CI SHALL check LiteLLM Prisma migrations and the Keycloak and Postgres major versions between releases, and block automatic rollback across a destructive migration or a Keycloak or Postgres major, in which case the backup is restored.

#### Scenario: Rollback on the same schema
- **WHEN** an operator rolls back from 1.4 to 1.3 after KeyConnect migrations of 1.4 ran
- **THEN** 1.3 starts and serves requests on the 1.4 schema

#### Scenario: Destructive LiteLLM migration
- **WHEN** the LiteLLM digest in 1.4 includes a migration that drops a column
- **THEN** CI marks automatic rollback to 1.3 as blocked and the release notes say rollback requires restoring the pre-upgrade backup

#### Scenario: Keycloak major changed
- **WHEN** release 1.4 moves Keycloak from major 25 to major 26 and an operator rolls back to 1.3
- **THEN** automatic rollback is blocked and the pre-upgrade backup is restored
