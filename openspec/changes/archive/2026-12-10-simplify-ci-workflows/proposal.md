# Proposal

## Why

Push CI took up to two hours (L2 shards, overlays, stack checks, deployment examples) and ten workflow files ran on
pushes, pull requests, schedules and by hand. Every red run blocked work and was retried in full. The release
workflow already builds and tests everything a release needs, so the slow suites only need to run there.

## What Changes

- **Two workflows**: `ci.yml` (push to `develop`, pull request, manual) runs the fast tests only: lint, types, L1,
  the pi package's L1 and tarball check, the release-script tests plus actionlint, the secret scan. No stack, no
  schedule.
- `release.yml` runs every stack test on the tagged code in a new `integration` job (L2 in 4 shards, L2 overlays,
  `checks`: image secret scan, LiteLLM hash check, recorded conformance plus the pi package's stack leg,
  previous-release api, L3 e2e). `images` and `publish` need it. Deployment examples and the per-OS desktop
  install tests stay as before. The release dry run (manual, any branch) runs the same set before a merge.
- **BREAKING (process)**: removed workflows: `faux-nightly.yml`, `nightly.yml`, `ci-desktop.yml`,
  `conformance-live.yml`, `restore-drill.yml`, `deploy.yml`. The live conformance suite, the full faux matrix
  (`KC_FAUX_FULL=1`), the restore drill (`ops/deploy/restore-check.sh`) and deploys (`deploy.sh` from the release
  bundle, docs/deploy.md) are run locally by a maintainer. Live account secrets live in no workflow.
- npm publish step renamed: its old name said "dry run" on a real publish.

## Capabilities

### New Capabilities

### Modified Capabilities
- `release-deployment`: release runs every stack test; no on-demand/nightly desktop, live, drill or deploy
  workflows; LiteLLM bump pull requests are checked by a maintainer's release dry run and local live run.
- `protocol-conformance`: recorded suite gates releases (not pull requests); live suite runs locally only; parity
  check runs with the recorded suite instead of a nightly job.
- `gateway-runtime`: LiteLLM update pipeline without CI-run suites on the bump pull request.

## Impact

`.github/workflows/*`, `.github/actionlint.yaml`, `tests/release/test_release_workflows.py`,
`tests/release/test_release_image_secrets.py`, `tests/conformance/test_workflow_gates.py` (rewritten),
`tests/conformance/test_live_policy.py` (removed), README, docs/deploy.md, AGENTS.md rows. No product code.
