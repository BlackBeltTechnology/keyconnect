## ADDED Requirements

### Requirement: Live conformance accounts, secrets and flakes
The live conformance suite SHALL use dedicated low-tier subscription test accounts and API key test accounts with a monthly spend cap. Its secrets SHALL stay with the maintainers who run it locally and MUST NOT be stored in any workflow or repository secret. A failing live test SHALL be retried twice before it counts as failed. During a provider outage a maintainer MAY merge a LiteLLM bump anyway; the release notes MUST name the failing provider.

#### Scenario: LiteLLM update pull request
- **WHEN** a maintainer opens a pull request with a new LiteLLM digest
- **THEN** no live test runs in any workflow and no live account secret is present; the pull request waits until a maintainer has run the live suite locally

#### Scenario: Flaky test
- **WHEN** a live test fails once and passes on the first retry
- **THEN** the test counts as passed

#### Scenario: Provider outage merge
- **WHEN** a maintainer merges a LiteLLM bump while a provider's live tests fail
- **THEN** the next release notes name the failing provider

### Requirement: LiteLLM runs without root
The LiteLLM service of every shipped setup SHALL run as a user without root rights. A server installed with an earlier release SHALL upgrade to it with the documented commands, without a manual change to its volumes.

#### Scenario: Upgrade from 0.5.1
- **WHEN** an operator upgrades a 0.5.1 server whose `model-map` volume belongs to root
- **THEN** every service starts, `verify` passes, and accounts, keys and model settings are unchanged

#### Scenario: Roll back
- **WHEN** the operator tries to go back to 0.5.1 after the upgrade without restoring the backup
- **THEN** keyconnect-api 0.5.1 is not a supported target (minimum rollback version 0.5.2), and restoring the backup the upgrade took brings 0.5.1 back with its data

## MODIFIED Requirements

### Requirement: LiteLLM updates arrive as tested pull requests
A maintainer SHALL move the LiteLLM digest by hand while preparing a release, in a pull request. Before the release tag the maintainer MUST run the release dry run on that branch (recorded-fixture conformance and every stack test). The tag runs the recorded suite again before it builds images and installers.

#### Scenario: Conformance passes
- **WHEN** the pull request carries a new LiteLLM digest and the dry run passes
- **THEN** the next release tag ships that digest

#### Scenario: Conformance fails
- **WHEN** a suite fails on that digest
- **THEN** it is not merged with that digest

## REMOVED Requirements

### Requirement: Live conformance test accounts and flakes
**Reason**: Renovate is gone; everything else moved unchanged to "Live conformance accounts, secrets and flakes".
**Migration**: None.
