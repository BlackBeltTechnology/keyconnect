# tests/conformance

Conformance: pi's own clients through the proxy, recorded fixtures by default, live in `conformance-live` (design D5).

| File | Purpose |
|---|---|
| `conftest.py` | Re-exports `kcfixtures`; `recorded(name, model)` loads `fixtures/<name>`; `pi_client(**payload)` runs `pi_client.mjs`. |
| `fixtures/openai-responses-text.json` | Seed Responses SSE stream (text). `MODEL` placeholder. Replaced by live recording in protocol-conformance group. |
| `package.json` | Pins `@earendil-works/pi-ai` 1.5.2 (pi's own client). |
| `pi_client.mjs` | Runs pi-ai `complete()` for one model/context from stdin; prints the AssistantMessage JSON. |
| `test_smoke.py` | Conformance exemplar: pi openai-responses → Caddy → LiteLLM → fake replay; checks pi's message and the upstream request. |
