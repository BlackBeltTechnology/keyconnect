## MODIFIED Requirements

### Requirement: Conformance suite gates every release and LiteLLM update
The suite SHALL run multi-turn thinking plus tool conversations for every model family over `openai-responses`, driven by pi's own clients through the proxy on the pinned LiteLLM version. Recorded-fixture tests SHALL run on every release and its dry run (pull request CI runs only the plugin-level subset without a stack); before a LiteLLM bump is merged a maintainer SHALL run the release dry run on its branch and the live suite locally. The live suite SHALL never run in a release. Any failure MUST block the merge or release, except as defined for listed families below.

#### Scenario: Regression in a LiteLLM update
- **WHEN** a LiteLLM version bump breaks signature round-trip for Claude
- **THEN** the conformance suite fails and the update is not merged or released

### Requirement: Live suite accounts and flake policy
The live suite SHALL use dedicated low-tier subscription accounts and API-key accounts with a monthly spend cap. It SHALL run only on a maintainer's machine (`KC_CONFORMANCE_LIVE=1`); its secrets MUST NOT be stored in any workflow. A failing live test SHALL be retried twice before it counts as failed. During a provider outage a maintainer may merge anyway, and the release notes SHALL record the skipped provider.

#### Scenario: Renovate pull request waits for approval
- **WHEN** Renovate opens a LiteLLM bump pull request
- **THEN** no live test runs in CI and no provider secret is exposed; the pull request waits until a maintainer has run the live suite locally

#### Scenario: Flaky live test
- **WHEN** a live test fails once and passes on its first retry
- **THEN** the suite passes

#### Scenario: Provider outage
- **WHEN** a live test fails three times because the provider is down and a maintainer merges anyway
- **THEN** the next release notes name the skipped provider

### Requirement: Output-side drop tests gate releases
The suite SHALL include output-side tests, streaming and non-streaming, that check every output item type a provider can return reaches the client or ends the response with the dialect's error. These tests MUST run on every release and its dry run.

#### Scenario: Output item lost
- **WHEN** a change makes the proxy omit a provider's output item from the client stream
- **THEN** the output-side drop test fails and the release is blocked

### Requirement: The pi package is part of the conformance suite
The suite SHALL drive the KeyConnect pi package through the stack from the package's own test harness on its pinned pi: a stack leg (every family, plus a family listed through a test list, over chat completions) in the release gate, and a live Claude leg wherever the suite runs live, where Claude's thinking signatures arrive byte-identical across a multi-turn tool conversation.

#### Scenario: Claude through the package
- **WHEN** the suite runs a Claude thinking plus tool conversation through the package
- **THEN** Claude accepts every turn and the signatures it receives are byte-identical to those it produced

#### Scenario: Listed family through the package
- **WHEN** a family is listed for chat completions and the suite sends one of its models through the package
- **THEN** the request reaches `/v1/chat/completions` and answers

## REMOVED Requirements

### Requirement: Nightly direct-versus-proxy parity
**Reason**: No nightly workflow remains.
**Migration**: The parity comparison runs with the recorded suite (requirement "Direct-versus-proxy parity on recorded shapes").

## ADDED Requirements

### Requirement: Direct-versus-proxy parity on recorded shapes
The recorded suite SHALL compare direct provider responses with the proxied responses for the same requests and report any difference in returned items, reasoning or signatures; it runs on every release.

#### Scenario: Parity difference found
- **WHEN** the proxied response for a request is missing an item present in the direct response
- **THEN** the parity check flags the request and the missing item
