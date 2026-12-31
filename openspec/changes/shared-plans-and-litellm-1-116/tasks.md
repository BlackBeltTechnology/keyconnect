# Tasks

Tests first in every group: seen red, then green. Tests of `test-plan.md` are folded into the group they check.

## 1. LiteLLM 1.116.0

- [x] 1.1 Pin the digest and the Python version together, drop `meteorjson.txt` with its tests and hash-check exception, build as root and end as `nonroot`,
  `model-map-init` as `0:0` in every example (D10, D11). Verify: image builds for both architectures, plugin unit suite runs.
- [x] 1.2 Install check on `_custom_strategy` (D6). Verify: test-plan 19, `test_touchpoints`.
- [x] 1.3 Thinking guard with LiteLLM's new signature and errors (D7). Verify: test-plan 20, conformance 4.10.
- [x] 1.4 Guard: adjacent thinking blocks of a text answer are replayed (D8). Verify: test-plan 21, 22.
- [x] 1.5 Classify the new write routes and workspaces (D9, `security-hardening`). Verify: test-plan 24.
- [x] 1.6 Adapt the remaining tests to renamed internals; the sweep sees Claude's Messages requests again. Verify: full stack run.
- [x] 1.7 Follow-up without its earlier turns refused, no provider called. Verify: test-plan 23.

## 2. Usage of Z.ai, Kimi and Gemini

- [x] 2.1 Definitions: request form, auth scheme, three body formats, Gemini's project (D1). Verify: test-plan 1 to 3.
  Ran: `test_accounts_usage.py` (L1), red first. Test bodies follow the forms in D1; no live account, no recorded body.
- [x] 2.1a Readings divided among lanes, moving resets, vanished windows (D1a to D1c). Verify: test-plan 4 to 7, 6a.
  Ran: `test_ledger_readings.py` (L1), red first; 5 and 6a on the stack in `tests/integration/test_accounts_usage.py`.
- [x] 2.2 First reading at connect, token refreshed first, `shared_all` waited for and announced (D2). Verify: 8 to 11.
  Ran: 10 and 11 at L1; 8 (Z.ai, Kimi, Claude) and 9 at L1 and on the stack. 9: slow, 500 and dropped answers.
- [x] 2.3 The fake provider can have no usage endpoint, and each new form. Verify: test-plan 8 red on 0.5.1.
  Ran: without a usage endpoint (what 0.5.1 had) the first request gets 429 on the stack. 0.5.1 itself was not run. Gemini's form at L1 only.
- [x] 2.4 A test that every subscription definition has a usage reading. Verify: test-plan 12.
  Ran: `test_every_subscription_has_a_usage_reading`.

## 3. Connecting

- [x] 3.1 "Z.ai API" next to "Z.ai GLM Coding Plan", key without a plan refused (D3). Verify: test-plan 13, 14.
  Ran: 13 at L1 with a fake `read_usage`/`no_plan`. NOT run: 13 at L2 and 14, which need the usage code of group 2 merged.
  At the merge: `connect_api_key` passes `usage` to `quota.first_reading`, else a plan connect asks the endpoint twice.
- [x] 3.2 No-credit message (D4). Verify: test-plan 15.
  Ran: L1 `test_accounts_connect_refusals.py`; error texts taken from LiteLLM 1.109.1 against a local fake.
- [x] 3.3 Unusable providers not offered, Heroku address required, sweep rule (D12). Verify: test-plan 25.
  Ran: `test_provider_sweep.py` on a test slot, image 1.109.1 (4 passed). Run again on 1.116.0.

## 4. Errors while chatting

- [x] 4.1 The provider's own error when every tried account failed and wider scrubbing
  (D5). Verify: test-plan 16 to 18.

## 5. Docs and release

- [x] 5.1 Remove `.github/renovate.json`; README, PROJECT.md, docs, `docs/architecture.md` section 5; release steps name the
  LiteLLM pin (`docs-sync`). Verify: docs tests, `ops/docs-impact.py`.
  Ran: `test_docs_site.py` + `test_design_system.py` (13 passed), `ops/docs-impact.py` with the two plugin pages reviewed (exit 0).
- [x] 5.2 Upgrade from 0.5.1 and roll back on a real install. Verify: test-plan 27; `.github/rollback-floor` is 0.5.2, `docs/deploy.md` says so.
- [ ] 5.3 `code-review` and `code-quality`, dry run green, list of known bugs shown to the user before the tag.
