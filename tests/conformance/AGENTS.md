# tests/conformance

Conformance: pi's own clients through the proxy, recorded fixtures by default, live in `conformance-live` (design D5).

| File | Purpose |
|---|---|
| `conftest.py` | Re-exports `kcfixtures`; puts this directory on `sys.path` (shared modules); `recorded(name, model)` loads `fixtures/<name>`; `pi_client(**payload)` runs `pi_client.mjs`. |
| `fixtures/openai-responses-text.json` | Seed Responses SSE stream (text). `MODEL` placeholder. Replaced by live recording in protocol-conformance group. |
| `package.json` | Pins `@earendil-works/pi-ai` 1.5.2 (pi's own client). |
| `pi_client.mjs` | Runs pi-ai `complete()` for one model/context from stdin; prints the AssistantMessage JSON. |
| `test_smoke.py` | Conformance exemplar: pi openai-responses → Caddy → LiteLLM → fake replay; checks pi's message and the upstream request (KeyConnect key). |
| `test_passthrough.py` | No prompt rewriting (4.4), 413/422 passed through (4.7), damaged signature forwarded unchanged and not stripped (4.10), redacted_thinking byte-identical (4.12), no parameter dropping + `store` allowlisted (4.15), unsupported input types 400 with 0 calls (4.17), every schema item type forwarded native / refused or bridged to Claude (`NATIVE_SHAPES`, 4.22). |
| `test_accounts_claude.py` | WP-accounts (6.34): Messages request to a Claude OAuth (`sk-ant-oat`) deployment: body unchanged (bar LiteLLM's explicit `stream: false`), Bearer token + LiteLLM OAuth beta/browser-access headers, no identity headers; client header forwarding xfail (LiteLLM does not forward). 3.39: same request through a throwaway plain LiteLLM (same image, plugin off, own config, `docker run --rm`) reaches the provider identical. |
| `schema_coverage.py` | `outcomes()` per schema item type and target class, `gaps(schema, declared, tested)`. |
| `test_schema_coverage.py` | Meta-test (4.22, E187): fixture case names untested + undeclared types; every SDK Responses item type has an outcome and a test. No stack. |
| `test_key_contract.py` | Key block/unblock on replica A effective on replica B within 60 s (4.24). |
| `test_live_policy.py` | Live flake policy (4.21, E186): the `conformance-live` pytest flags (`--reruns N`) on a scripted test: fail,fail,pass exits 0; three failures exit 1 after 3 attempts. No stack. |
| `test_spend_log_contract.py` | Spend-log contract (4.25, E190): installed LiteLLM Prisma `LiteLLM_SpendLogs` keeps the cross-check fields (key, model, tokens, spend, startTime); a renamed field is named. No stack. |
| `golden.py` | `diff` (field paths, `<path>: item order`), `check_replay`, `parity(request_id, direct, proxy)` (item types in order + signature presence; text ignored). |
| `test_golden_compare.py` | Golden replay diff lists `usage.output_tokens` and item order (4.26); parity ignores text, flags missing signature and reordered reasoning (4.28). No stack. |
| `release_gate.py` | `blockers(results, listed)`: listed families gated on their chat run, others on `openai-responses`; CLI exits 1 when blocked (for the release workflow). |
| `test_release_gate.py` | Listed/unlisted Kimi gate cases (4.20, E185) and the CLI exit code. No stack. |
