# tests/conformance

Conformance: pi's own clients through the proxy, recorded fixtures by default, live in `conformance-live` (design D5).

| File | Purpose |
|---|---|
| `conftest.py` | Re-exports `kcfixtures`; `recorded(name, model)` loads `fixtures/<name>`; `pi_client(**payload)` runs `pi_client.mjs`. |
| `fixtures/openai-responses-text.json` | Seed Responses SSE stream (text). `MODEL` placeholder. Replaced by live recording in protocol-conformance group. |
| `package.json` | Pins `@earendil-works/pi-ai` 1.5.2 (pi's own client). |
| `pi_client.mjs` | Runs pi-ai `complete()` for one model/context from stdin; prints the AssistantMessage JSON. |
| `test_smoke.py` | Conformance exemplar: pi openai-responses → Caddy → LiteLLM → fake replay; checks pi's message and the upstream request. |
| `test_passthrough.py` | No prompt rewriting (4.4), 413/422 passed through (4.7), damaged signature forwarded unchanged and not stripped (4.10), redacted_thinking byte-identical (4.12), no parameter dropping (4.15 part). |
| `test_key_contract.py` | Key block/unblock on replica A effective on replica B within 60 s (4.24). |
