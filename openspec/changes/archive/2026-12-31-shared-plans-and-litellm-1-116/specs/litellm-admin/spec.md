## MODIFIED Requirements

### Requirement: Gateway updates are pull requests
Updates to the LiteLLM version SHALL be part of a KeyConnect release: a maintainer moves the pinned digest in a pull request gated by the conformance suites. KeyConnect SHALL offer no update page. The pipeline and rollback are defined in gateway-runtime.

#### Scenario: New LiteLLM release
- **WHEN** LiteLLM publishes a newer `main-stable` image
- **THEN** nothing changes on any server until a KeyConnect release with it is installed
