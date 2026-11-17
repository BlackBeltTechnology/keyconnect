# .github

| File | Purpose |
|---|---|
| `workflows/ci.yml` | PR/push CI: lint (ruff, rustfmt, clippy), types (mypy, tsc e2e), unit (pytest, vitest, cargo test), stack (L2, recorded conformance, L3 on one compose stack), secrets (gitleaks). |
| `workflows/conformance-live.yml` | Live conformance in protected env `conformance-live` (required reviewer set in repo settings); on dispatch and LiteLLM Dockerfile changes. |
