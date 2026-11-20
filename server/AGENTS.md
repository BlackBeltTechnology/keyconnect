# server

Python workspace (`uv`): `plugin/` (LiteLLM plugin), `api/` (keyconnect-api), `web/` (web client, Vite).

| File | Purpose |
|---|---|
| `conftest.py` | Guard for every server test: a non-loopback connection or `litellm.validate_environment` fails the test; DNS answers like an offline machine (`socket.gaierror`). |
