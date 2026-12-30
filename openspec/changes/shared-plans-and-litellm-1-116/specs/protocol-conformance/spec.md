## ADDED Requirements

### Requirement: Live suite accounts, secrets and flakes
The live suite SHALL use dedicated low-tier subscription accounts and API-key accounts with a monthly spend cap. It SHALL run only on a maintainer's machine (`KC_CONFORMANCE_LIVE=1`); its secrets MUST NOT be stored in any workflow. A failing live test SHALL be retried twice before it counts as failed. During a provider outage a maintainer may merge anyway, and the release notes SHALL record the skipped provider.

#### Scenario: LiteLLM update pull request
- **WHEN** a maintainer opens a pull request with a new LiteLLM digest
- **THEN** no live test runs in CI and no provider secret is exposed; the pull request waits until a maintainer has run the live suite locally

#### Scenario: Flaky live test
- **WHEN** a live test fails once and passes on its first retry
- **THEN** the suite passes

#### Scenario: Provider outage
- **WHEN** a live test fails three times because the provider is down and a maintainer merges anyway
- **THEN** the next release notes name the skipped provider

## MODIFIED Requirements

### Requirement: Conformance suite gates every release and LiteLLM update
The suite SHALL run multi-turn thinking plus tool conversations for every model family over `openai-responses`, driven by pi's own clients through the proxy on the pinned LiteLLM version. Recorded-fixture tests SHALL run on every release and its dry run; a LiteLLM bump is merged only after a maintainer's release dry run. The live suite SHALL never run in a release. Any failure MUST block the merge or release, except for listed families below.

#### Scenario: Regression in a LiteLLM update
- **WHEN** a LiteLLM version bump breaks signature round-trip for Claude
- **THEN** the conformance suite fails and the update is not merged or released

### Requirement: Routing touchpoint tests
The suite SHALL check on every LiteLLM bump that `router.set_custom_routing_strategy` still installs the KeyConnect strategy and the router holds that same strategy afterwards, that the router uses it for every request, that the strategy re-installs itself after a router rebuild, and, when gateway retry is enabled, that a retry re-invokes the strategy with the failed deployment excluded.

#### Scenario: Retry no longer re-invokes the strategy
- **WHEN** gateway retry is enabled and a bumped LiteLLM version retries on a deployment without calling the KeyConnect strategy
- **THEN** the touchpoint test fails and the bump cannot be merged

#### Scenario: Strategy no longer honoured
- **WHEN** a bumped LiteLLM version routes a request without calling the KeyConnect strategy
- **THEN** the touchpoint test fails and the bump cannot be merged

## REMOVED Requirements

### Requirement: Live suite accounts and flake policy
**Reason**: Renovate is gone; everything else moved unchanged to "Live suite accounts, secrets and flakes".
**Migration**: None.
