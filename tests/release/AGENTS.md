# tests/release

CI-class release tests (WP-release): no running stack, only the `docker compose` CLI, shell scripts and workflow
files. Run by `ci.yml` job `release`: `uv run pytest tests/release`.

| File | Purpose |
|---|---|
| `test_release_compose.py` | Production stack = `compose.yaml` + `compose.prod.yaml` with `.env.example`: 8 long-running + 3 one-shot services, 10 s/3-retry health checks, released images by version, third-party by digest, only proxy on 80/443, no fixed domain, https URLs (13.5). |
