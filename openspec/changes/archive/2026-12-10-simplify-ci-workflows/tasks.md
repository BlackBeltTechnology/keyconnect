# Tasks

## 1. Workflows

- [x] 1.1 `ci.yml`: fast tests only (lint, types, unit, pi-provider, release, secrets); drop `stack`, `examples`, schedule
- [x] 1.2 `release.yml`: `integration` job (L2 shards, overlays, checks) replaces `conformance`; `images`/`publish` need it
- [x] 1.3 Remove `faux-nightly`, `nightly`, `ci-desktop`, `conformance-live`, `restore-drill`, `deploy` workflows; actionlint config
- [x] 1.4 npm publish step name no longer says "dry run"; previous-api tag lookup via `git for-each-ref`

## 2. Tests

- [x] 2.1 `tests/release/test_release_workflows.py`: only ci + release; CI fast set; release `integration` set; no live secret anywhere
- [x] 2.2 `tests/release/test_release_image_secrets.py`: image scan in release `integration`
- [x] 2.3 `tests/conformance/test_workflow_gates.py` rewritten; `test_live_policy.py` removed

## 3. Docs

- [x] 3.1 README, docs/deploy.md, docs/architecture.md, test docstrings, AGENTS.md rows
