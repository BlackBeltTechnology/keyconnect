# KeyConnect

KeyConnect is a lean key router for AI coding tools, built on **unmodified, auto-updated LiteLLM**. A team
connects its subscription accounts (Claude, ChatGPT/Codex, Gemini, Copilot) and API keys once; every member gets
one API key for pi, Codex, Claude Code or any SDK, and requests are routed across the group's accounts with quota
sharing, gifts and a queue, inside Keycloak groups. Main goal: no silent message drops and no lost thinking
signatures.

- **Server:** a thin LiteLLM plugin (`server/plugin`, extension points only, never a fork) and `keyconnect-api`
  (`server/api`, FastAPI): web client and KPI API, sign-in (Keycloak), provider OAuth, LiteLLM sync, sharing,
  installers and app updates.
- **Web client:** `server/web` (Vite). **Desktop app:** `client/` (Tauri 2) to connect accounts and share quota.
- **Stack:** one Docker Compose stack (`ops/`): Caddy (TLS for `<domain>`, `gateway.<domain>`,
  `kcadmin.<domain>`), LiteLLM + plugin, keyconnect-api, Keycloak, Postgres, two Redis, nightly encrypted backups.

## Deploy

See **[docs/deploy.md](docs/deploy.md)**: install from signed release images, first admin, upgrade
(`ops/upgrade.sh`), rollback, backups and `ops/restore-check.sh`, operator alerts, break-glass.

```bash
cp ops/.env.example ops/.env   # set KEYCONNECT_VERSION, KEYCONNECT_DOMAIN and every secret
cd ops && docker compose up -d --wait
```

## Develop

```bash
uv sync --all-packages --all-groups                      # Python workspace (plugin + api)
npm ci --prefix server/web && npm ci --prefix client     # web client, Tauri CLI
ops/dev-env.sh                                           # ops/.env with random dev secrets
docker compose -f ops/compose.yaml up -d --wait --build  # dev stack on http://localhost:8480
uv run pytest server                                     # L1 Python
uv run pytest tests/release                              # release and deployment checks
```

Side-by-side test stacks: `ops/test-stack.sh <slot> up -d --wait --build`, then
`eval "$(ops/test-stack.sh env <slot>)"; KC_STACK_UP=1 uv run pytest tests/integration`.

Design and requirements: `openspec/changes/archive/2026-11-20-build-keyconnect-gateway/`; work packages and contracts:
[docs/architecture.md](docs/architecture.md); contributor rules: [AGENTS.md](AGENTS.md).

## Releases

A `v<version>` tag runs `.github/workflows/release.yml`: dependency audit, recorded conformance, multi-arch images
signed with cosign, desktop installers from `.github/workflows/_desktop-build.yml` on 6 native runners (macOS .dmg
arm64/x64, Windows NSIS Setup.exe + portable .zip x64/ARM64, Linux AppImage + .deb x64/arm64; signed and notarized
where the signing secrets exist, otherwise published as unsigned), Tauri update signatures, `SHA256SUMS`, and the
`keyconnect-installers` image the server serves them from; a successful release triggers `deploy.yml`. Unsigned
test builds of any commit: Actions > ci-desktop > Run workflow. LiteLLM updates arrive as Renovate pull requests
gated by recorded and live conformance.
