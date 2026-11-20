# tests/release

CI-class release tests (WP-release): no running stack, only the `docker compose` CLI, shell scripts and workflow
files. Run by `ci.yml` job `release`: `uv run pytest tests/release`.

| File | Purpose |
|---|---|
| `test_release_compose.py` | Production stack = `compose.yaml` + `compose.prod.yaml` with `.env.example`: 8 long-running + 3 one-shot services, 10 s/3-retry health checks, released images by version, third-party by digest, only proxy on 80/443, no fixed domain, https URLs (13.5); local staging overlay (`kc.localhost:8443` URLs, loopback port, `caddy adapt`: ACME by default, internal CA with the switch) (13.1). |
| `test_release_upgrade.py` | `ops/upgrade.sh` with stub `cosign`/`docker`: order verify -> backup -> pull -> up; unsigned image or failed backup stops before the pull. |
| `test_release_supply_chain.py` | Enterprise scan (3.9); LiteLLM hash check names an overwritten `certifi/cacert.pem` (3.10, 13.31; skipped without local litellm images). |
| `test_release_scripts.py` | Rollback notes (13.45), audit gate (13.37), release file set (13.32/13.33 file level).; conformance families list (4.29) |
| `test_release_workflows.py` | Signing secrets only in `release.yml` jobs with environment `release`; tag-only release; live conformance env + retries; monthly drill alert (13.36); desktop verification split: per-OS scan/smoke/status report, publish gated by `desktop-checklist` (12.39 workflow half); `stack` job runs the previous release api on the new schema (13.18); release runs recorded + live conformance before `images`/`publish` (4.23/4.30); `KC_LIVE_*` secrets only in `conformance-live` jobs' pytest step, fork-PR guard (4.31, 13.43); live flake policy `--reruns 2` run on fail-pass / fail-fail-pass / fail-fail-fail (13.43, needs `uv` network once).; server artifacts jobs in order before publish, deploy.yml dispatch-only (13.102, 13.104). |
| `test_release_server_bundle.py` | Server bundle file list, digest pins, offline override (`server_bundle.py`); `install.sh` with stub docker/cosign: init secrets, unfilled `.env` refused, online verify+pull, offline SHA256SUMS + load, upgrade backup first (13.101). |
| `test_release_keycloak_image.py` | Keycloak image build with the `spi` stage replaced by a jar-less named context fails on `keyconnect-events.jar`; release `images` job builds (load) before the push step (13.6 without-jar half). |
| `test_release_image_secrets.py` | `image_secret_scan.py` on busybox test images: canary in a deleted layer + env found, clean image passes, key block found / header alone not / third-party test fixture skipped but seeded value still found; release + ci seed `.env` and scan before push (13.46). |
| `test_no_test_switches_in_prod.py` | No `KEYCONNECT_TEST_*` switch in the deployed compose files or the rendered production config (guards the test-clock-gated SSRF and clock overrides). |
| `test_brand_icons.py` | Brand icons from `assets/brand/generate.sh`: Keycloak and LiteLLM favicons, LiteLLM logos, Tauri app icons are the key (not a single-colour placeholder), tray template monochrome; stdlib PNG decode. |
