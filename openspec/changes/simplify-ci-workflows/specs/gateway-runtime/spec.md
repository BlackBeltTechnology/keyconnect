## MODIFIED Requirements

### Requirement: LiteLLM update pipeline
Renovate SHALL track LiteLLM `main-stable` and open a pull request pinning the new digest. Before merge a maintainer MUST run the release dry run on it (recorded-fixture suite and every stack test) and the live suite locally (see `protocol-conformance`); a failure blocks the merge. A merge leads to a release tag that builds images and installers. Operators bump `KEYCONNECT_VERSION` by Renovate or by hand.

#### Scenario: New LiteLLM release passes
- **WHEN** LiteLLM publishes a new `main-stable` image and both conformance suites pass on it
- **THEN** a pull request with the new digest is ready for a person to merge

#### Scenario: New LiteLLM release breaks conformance
- **WHEN** the conformance suite fails on the bumped digest
- **THEN** the pull request is not merged and the running version is unchanged
