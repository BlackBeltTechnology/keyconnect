# server

Python workspace (`uv`): `plugin/` (LiteLLM plugin), `api/` (keyconnect-api), `web/` (web client, Vite).

| File | Purpose |
|---|---|
| `conftest.py` | Guard for every server test: a non-loopback connection or `litellm.validate_environment` fails the test; DNS answers like an offline machine (`socket.gaierror`). Also the ONE Postgres + ONE Redis container of the whole `server` session (`pg_base_url`, `pg_db`, `pg_url`, `redis_url`; see `api/tests/AGENTS.md`). |
