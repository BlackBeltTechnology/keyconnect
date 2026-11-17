# tests/integration

L2: pytest against the compose dev stack (`ops/compose.yaml`) with fake providers. Run: `uv run pytest tests/integration`.

| File | Purpose |
|---|---|
| `conftest.py` | Re-exports `kcfixtures`. |
| `fake_provider/app.py` | Fake upstream (OpenAI chat, Responses, Anthropic messages; streaming). `POST /_control` per-model rule {status, delay_ms, headers, body, sse, times}; `GET /_requests` log; `POST /_reset`. |
| `kcfixtures.py` | Session `stack` (starts compose unless `KC_STACK_UP=1`), `master_key`, `fake` (Fake), `clock` (Clock.advance → redis-kc `kc:test:clock_offset_ms`), `litellm_admin` per replica, `fake_deployment`. |
| `kcstack.py` | Constants `ROOT`, `COMPOSE`, `PROXY` (`KC_BASE_URL`), `LITELLM`, `FAKE`, `FAKE_INTERNAL`; `wait_until()`. |
| `test_stack_smoke.py` | L2 exemplar: Caddy health, fake answer through Caddy, status/delay control, replica B serves the deployment, test clock. |
