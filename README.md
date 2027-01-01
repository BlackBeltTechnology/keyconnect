# KeyConnect

KeyConnect lets a team share its AI subscriptions. Connect your Claude, ChatGPT/Codex, Gemini and Copilot accounts
and API keys once; every member gets one API key for pi, Codex, Claude Code or any SDK, and each request goes to an
account in the group that has room, with quota sharing, gifts and a queue, inside KeyConnect groups. It runs on
**unmodified LiteLLM**, updated with each release. Main goal: no silent message drops and no lost thinking signatures.

**Documentation:** [docs/index.md](docs/index.md), or as a website: `uv run mkdocs serve -a 127.0.0.1:8090` and open
<http://127.0.0.1:8090>.

| I want to | Read |
|---|---|
| Understand groups, accounts, gifts and spare tokens | [Concepts](docs/get-started/concepts.md) |
| Install a server | [Install](docs/get-started/install.md), then [First admin](docs/get-started/first-admin.md) |
| Use KeyConnect with my tools | [For members](docs/members/index.md) |
| Run my group | [For group admins](docs/group-admins/index.md) |
| Administer KeyConnect | [For admins](docs/admins/index.md), [The KeyConnect plugin](docs/admins/plugin.md) |
| Know what LiteLLM still does | [LiteLLM and KeyConnect](docs/admins/litellm.md) |
| Upgrade, back up, restore, use my own proxy | [Deploy and operate](docs/deploy.md), [Deployment examples](docs/deploy/examples/README.md) |
| Move KeyConnect to a new server | [Move to a new server](docs/operate/move-server.md) |

## Install

On a Linux server with Docker 25+, the Compose plugin 2.24+, Python 3.11+, and two DNS names (`<domain>`,
`gateway.<domain>`) pointing at it:

```bash
V=0.9.0                                                # the release you install
sha256sum --ignore-missing -c SHA256SUMS               # after downloading keyconnect-server-$V.tar.gz
sudo mkdir -p /opt/keyconnect /etc/keyconnect && sudo chown "$USER" /opt/keyconnect /etc/keyconnect
tar -xzf keyconnect-server-$V.tar.gz -C /opt/keyconnect --strip-components=1
cp -R /opt/keyconnect/docs/deploy/examples/single-host /opt/keyconnect/docs/deploy/examples/_shared /etc/keyconnect/
cd /etc/keyconnect/single-host && cp .env.example .env && chmod 600 .env
# set KEYCONNECT_PUBLIC_URL and KEYCONNECT_VERSION in setup.toml, replace every CHANGE-ME in .env
/opt/keyconnect/deploy.sh check setup.toml && /opt/keyconnect/deploy.sh up setup.toml
```

Every step, the secrets you need and the setups for your own proxy or managed databases:
[Install](docs/get-started/install.md). Then create the first admin: [First admin](docs/get-started/first-admin.md).

## What is in this repository

- **Server:** a thin LiteLLM plugin (`server/plugin`, extension points only, never a fork) and `keyconnect-api`
  (`server/api`, FastAPI): web workspace and KPI API, sign-in (Keycloak, sign-in only), provider OAuth, LiteLLM sync, sharing,
  installers and app updates. The KeyConnect admin workspace runs inside LiteLLM's admin site as a UI plugin.
- **Web workspace:** `server/web` (Vite). **Desktop app:** `client/` (Tauri 2) to connect accounts and share quota.
- **Deployment:** `deploy.sh` with modules for the edge (TLS for the two hosts), LiteLLM + plugin, keyconnect-api,
  Keycloak, Postgres, two Redis and nightly encrypted backups, each replaceable by what you already run.
- **Documentation:** `docs/`, built with MkDocs Material (`mkdocs.yml`).

## Develop

```bash
uv sync --all-packages --all-groups                      # Python workspace (plugin + api, docs tooling)
npm ci --prefix server/web && npm ci --prefix client     # web client, Tauri CLI
ops/dev-env.sh                                           # ops/.env with random dev secrets
ops/test-stack.sh 0 up --build                           # dev/test stack on http://localhost:8480 (deploy.sh)
uv run pytest server ops/deploy                          # L1 Python
uv run pytest tests/release                              # release and deployment checks
uv run mkdocs serve -a 127.0.0.1:8090                    # documentation site on http://127.0.0.1:8090
```

Side-by-side test stacks: `ops/test-stack.sh <slot> up -d --wait --build`, then
`eval "$(ops/test-stack.sh env <slot>)"; KC_STACK_UP=1 uv run pytest tests/integration`.

Requirements: `openspec/specs/` (current), changes in `openspec/changes/`. Work packages and contracts:
[Architecture](docs/architecture.md). Contributor rules: [AGENTS.md](AGENTS.md).

## LiteLLM

KeyConnect pins a LiteLLM release and uses only its extension points. A maintainer updates LiteLLM by hand while
preparing a KeyConnect release, and runs the release dry run and the live conformance suite before merging. A server
gets it when you upgrade KeyConnect. What stays in
LiteLLM's own admin pages and links to LiteLLM's documentation: [LiteLLM and KeyConnect](docs/admins/litellm.md).
LiteLLM itself: [github.com/BerriAI/litellm](https://github.com/BerriAI/litellm),
[docs.litellm.ai](https://docs.litellm.ai/).

## Releases

A `v<version>` tag runs `.github/workflows/release.yml`: dependency audit, recorded conformance, multi-arch images
signed with cosign, desktop installers from `.github/workflows/_desktop-build.yml` on 6 native runners (macOS .dmg
arm64/x64, Windows NSIS Setup.exe + portable .zip x64/ARM64, Linux AppImage + .deb x64/arm64; the macOS apps
are always signed and notarized, Windows and Linux files are signed where their secrets exist, otherwise published as
unsigned), Tauri update signatures, `SHA256SUMS`, and the
`keyconnect-installers` image the server serves them from; deployment is manual ([Deploy and operate](docs/deploy.md)).
Test builds of any branch: the release dry run (Actions > release > Run workflow), which also runs every stack test.
