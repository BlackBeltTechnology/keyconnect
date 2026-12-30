# Tasks

Tests first in every group: seen red, then green. Tests of `test-plan.md` are folded into the group they check.

## 1. LiteLLM 1.116.0

- [ ] 1.1 Pin the digest and the Python version together, drop `meteorjson.txt`, build as root and end as `nonroot`,
  `model-map-init` as `0:0` in every example (D10, D11). Verify: image builds for both architectures, plugin unit suite runs.
- [ ] 1.2 Install check on `_custom_strategy` (D6). Verify: `test_hooks`, `test_touchpoints`, routing stack tests.
- [ ] 1.3 Thinking guard with LiteLLM's new signature and errors (D7). Verify: conformance 4.10.
- [ ] 1.4 Two thinking blocks before a text: root cause, then keep them or record why not (D8). Verify: the recorded case.
- [ ] 1.5 Classify the new write routes and workspaces (D9, `security-hardening`). Verify: `test_litellm_write_routes`.
- [ ] 1.6 Adapt the remaining tests to renamed internals; the sweep sees Claude's Messages requests again. Verify: full stack run.
- [ ] 1.7 Follow-up without its earlier turns refused, no provider called. Verify: conformance.

## 2. Usage of Z.ai, Kimi and Gemini

- [ ] 2.1 Definitions: request form, auth scheme, three body formats; parsers from recorded bodies (D1). Verify: L1.
- [ ] 2.2 First reading at connect; `shared_all` waited for (D2). Verify: L1, L2 "shared with all groups answers at once".
- [ ] 2.3 The fake provider can have no usage endpoint, and each new form. Verify: L2 red on 0.5.1 for all three.
- [ ] 2.4 A test that every subscription definition has a usage reading. Verify: red without `quota`.

## 3. Connecting

- [ ] 3.1 "Z.ai API" next to "Z.ai GLM Coding Plan", key without a plan refused (D3). Verify: L1, L2.
- [ ] 3.2 No-credit message (D4). Verify: L1 over recorded provider texts; a wrong key keeps its message.
- [ ] 3.3 Unusable providers not offered, Heroku address required, sweep rule (D12). Verify: L1, sweep.

## 4. Errors while chatting

- [ ] 4.1 The provider's own error when every tried account failed (D5). Verify: L1, L2 in all three dialects, streamed too.

## 5. Docs and release

- [ ] 5.1 Remove `.github/renovate.json`; README, PROJECT.md, docs, `docs/architecture.md` section 5; release steps name the
  LiteLLM pin (`docs-sync`). Verify: docs tests, `ops/docs-impact.py`.
- [ ] 5.2 Upgrade from 0.5.1 and roll back on a real install. Verify: `verify` passes; minimum rollback version decided.
- [ ] 5.3 `code-review` and `code-quality`, dry run green, list of known bugs shown to the user before the tag.
