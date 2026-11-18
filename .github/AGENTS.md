# .github

| File | Purpose |
|---|---|
| `workflows/ci.yml` | PR/push CI: lint (ruff, rustfmt, clippy), types (mypy, tsc e2e), unit (pytest, vitest, cargo test), stack (canary-seeded `ops/.env`, image secret scan of the built images, L2, LiteLLM hash check, recorded conformance, previous release tag's api image on this schema via `previous-api-compat.sh` (skip notice without a tag), L3 on one compose stack), release (`tests/release`, actionlint), secrets (gitleaks). |
| `workflows/conformance-live.yml` | Live conformance in protected env `conformance-live` (required reviewer set in repo settings); on dispatch and LiteLLM Dockerfile changes; fork PRs never start the job (`if:` head repo = this repo); `KC_LIVE_CLAUDE_OAT` from the environment's secrets only into the pytest step; failing tests retried twice (`--reruns 2`). |
| `workflows/release.yml` | Tag `v*`: enterprise scan, osv audit gate, images api/litellm/keycloak/backup amd64+arm64 (canary-seeded `ops/.env`, LiteLLM hash check and image secret scan before push) + cosign keyless; Tauri builds on 5 native runners (version from tag, updater artifacts, Apple/Windows signing), `scan-binary.sh`, `startup-smoke.sh`, per-OS status summary, `collect-bundle.sh`; `desktop-checklist` job (protected environment = per-OS manual sign-off, `client/RELEASE-CHECKLIST.md`) gates images and publish; `conformance` (recorded, output-drop tests incl.) and `conformance-live` (env `conformance-live`, same as conformance-live.yml) gate images and publish; publish: GPG (.rpm signed, `.asc` for .deb/AppImage), SHA256SUMS, `check_release_set.py`, `keyconnect-installers` image + cosign, notes, GitHub release. Signing only in environment `release`. |
| `workflows/restore-drill.yml` | Monthly: CI stack dump via `backup.sh now`, `ops/restore-check.sh`; failure opens a `restore-drill` issue. |
| `renovate.json` | Renovate: LiteLLM `main-stable` digest in `ops/litellm/Dockerfile` (regex manager), label `litellm-bump`, no automerge. |
| `actionlint.yaml` | actionlint config (`windows-11-arm` runner label). |
| `scripts/enterprise_scan.py` | AST scan of the plugin for LiteLLM enterprise imports (lazy and `import_module` too); prints file:line. |
| `scripts/litellm-hash-check.sh` | `<official> <built>`: sha256 of site-packages minus the plugin; changed/removed/added files fail. |
| `scripts/audit_gate.py` | osv-scanner JSON -> fail on CVSS >= 7 or high/critical. |
| `scripts/check_release_set.py` | `<dir> <version>`: 9 installers, 5 update files + `.sig`, 4 `.asc`, SHA256SUMS hashes, key, fingerprint; nothing else (no manifest). |
| `scripts/collect-bundle.sh` | Renames one Tauri bundle dir's outputs to `KeyConnect_<v>_<arch>.<fmt>` (+ `.sig`). |
| `scripts/image_secret_scan.py` | `--env <file>... <image>...`: streams `docker save` (nothing on disk); every layer file, config (env, history) and manifest searched for the `.env` secret values (names with SECRET/PASSWORD/_KEY/TOKEN/CANARY, >= 12 chars), age identities and full private key blocks (skipped only in third-party `site-packages/*/test(s)/`); findings name the variable, never the value (X438). |
| `scripts/previous-api-compat.sh` | `<api image> <version> [pytest paths]`: swaps the stack's keyconnect-api for the previous release (`--no-deps`, no migrate), waits healthy, runs the smoke suite, restores this build's api on exit (13.18). |
| `scripts/rollback_notes.py` | Rollback section: new destructive LiteLLM Prisma migration or Postgres/Keycloak major -> "restore the pre-upgrade backup". |
| `scripts/release-notes.sh` | `<tag>`: extracts migrations/versions of previous and new tag, runs `rollback_notes.py`, lists merged `provider-outage` PRs. |
