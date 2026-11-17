# server/api

`keyconnect-api` (FastAPI, uv): web client, KPI API, BFF sessions, auth gate, catalog, provider OAuth,
LiteLLM sync and reconcile (design D16). Tests: `uv run pytest server/api`.

| File | Purpose |
|---|---|
| `pyproject.toml` | Service package; deps fastapi, uvicorn. |
| `src/keyconnect_api/__init__.py` | Package marker, `__version__`. |
| `src/keyconnect_api/app.py` | `create_app(web_dist=None)`; `GET /healthz`; mounts built web client from `KEYCONNECT_WEB_DIST` (default `/web`) if `index.html` exists. |
| `src/keyconnect_api/jobs.py` | `python -m keyconnect_api.jobs {migrate|model-map-init}`; no-ops until their groups land. |
| `src/keyconnect_api/settings.py` | `load(env)` → `Settings(domain, http_port)`; `origin`, `admin_hosts`. Default domain `keyconnect.example.com`. |
| `tests/unit/` | L1 pytest. `test_smoke.py` is the exemplar; `test_settings.py`. |
