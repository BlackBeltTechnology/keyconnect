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

### Requirement: Unmodified LiteLLM image
The gateway image SHALL be built `FROM` the official LiteLLM image pinned by digest, adding only the keyconnect-plugin package and configuration, and replacing one dependency: `orjson` (flaws with no fixed release) by the hash-pinned `meteorjson` wheels and their `orjson` import shim. It MUST NOT contain a fork or a source patch. KeyConnect MUST NOT import or enable `litellm-enterprise` and MUST use no licensed LiteLLM feature; the official image may ship that package under its own licence, and its licence review is an open question.

#### Scenario: Gateway image contents
- **WHEN** the gateway image is built for a release
- **THEN** its base layer is the official LiteLLM image referenced by an immutable digest
- **AND** the only additions are the keyconnect-plugin package, configuration files and the pinned `meteorjson` wheels, and the only removal is `orjson`

#### Scenario: No enterprise feature enabled
- **WHEN** the plugin and configuration are scanned in CI
- **THEN** no module imports `litellm_enterprise` and no configuration key enables a licensed feature

#### Scenario: The known orjson flaws are gone
- **WHEN** the built gateway image runs the published triggers of GHSA-8w9h-qcf8-jg86, GHSA-gxwc-9pfr-x84p and GHSA-x24x-6cph-g679
- **THEN** none reproduces, and `import orjson` loads `meteorjson`

### Requirement: Plugin install leaves LiteLLM unchanged
The plugin SHALL be installed with `pip install --no-deps`, with its dependencies pinned to versions compatible with the pinned LiteLLM image. A CI hash check MUST prove that every LiteLLM package file and every dependency file in the gateway image is identical to the official image, except the `orjson` to `meteorjson` swap.

#### Scenario: Hash check after install
- **WHEN** CI compares file hashes of the installed LiteLLM package and its dependencies in the gateway image against the official image
- **THEN** every hash matches and the build passes

#### Scenario: Plugin would change a dependency
- **WHEN** a plugin change would upgrade `httpx` inside the gateway image
- **THEN** the hash check fails and the image is not released
