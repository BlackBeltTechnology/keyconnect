# Proposal

## Why

The server stack has one architecture hard-coded into it.
- **It owns the host.** It publishes 80/443, runs Caddy as the edge with its own ACME certificates, and bundles its own Postgres, Redis and Keycloak.
- **Values are fixed in code.** Service addresses, hostnames and limits are hard-coded in `ops/compose*.yaml`, `ops/caddy/Caddyfile` and the API (`PROXY_HOST = "proxy"` in `security/ratelimit.py`).
- **The install script fixes the layout.** `ops/install.sh` always applies the same compose files.

Companies that already run Traefik, Caddy, a load balancer, managed Postgres/Redis or their own Keycloak cannot install KeyConnect without editing shipped files. On those hosts:
- the install fails on taken ports;
- ACME fails;
- a TLS-terminating front causes a redirect loop;
- every client shares one IP for rate limits.

Company best practice is that KeyConnect ships **no architecture at all**. We ship the application images, one generic deployment script, the module format, the edge security contract and its test suite. The operator writes their own modules and setup for their own infrastructure. The docs give a worked example for every type.

## What Changes

- **What a release ships.** Only these:
  - **Images:** `litellm` with the plugin, `keyconnect-api`, `keycloak` with the `keyconnect-events` SPI and theme, `installers`, `migrate` and the other one-shot jobs.
  - **Script:** `ops/deploy.sh`.
  - **Module format:** its specification and validator.
  - **Edge route contract:** and its conformance suite.
  - **Example docs.**

  The release ships no compose file, no Caddyfile, no module and no setup.
  - **BREAKING (ops/release):** the release bundle no longer contains a ready-to-run stack.
  - **BREAKING (ops/release):** `ops/compose*.yaml`, `ops/caddy/Caddyfile`, `install.sh`, `upgrade.sh` and `staging.sh` leave `ops/`. Their content becomes worked examples in the docs.
- **One deployment script with no architecture in it.**
  - `ops/deploy.sh` has the commands `check`, `plan`, `up`, `upgrade`, `down`, `status`, `backup`, `verify` and `migrate`.
  - It knows no service, host, port, proxy, database or orchestrator.
  - It reads the operator's setup file, loads the operator's modules, validates them against the module format, resolves their slots, runs their preflight checks, and runs them.
  - Adding an architecture never changes the script.
- **Module format (the only fixed interface).** A module is a directory the operator owns. Its manifest declares:
  - **Runtime artifact:** what it runs, for example a compose fragment.
  - **Settings:** the settings it reads, with defaults, and the settings it requires.
  - **Provides/requires:** the abstract slots it provides and requires. Examples:
    - an edge module provides `route-contract` and requires `api.url`, `litellm.urls`, `keycloak.url`;
    - a database module provides `db.<name>.url`.
  - **Preflight checks.**
  - **Contract-test target:** how `verify` reaches it.

  KeyConnect's images read every dependency from slot values or settings, never from a fixed hostname. The script fails before start, naming the module and setting, when:
  - a required slot is unfilled or filled twice;
  - a setting contradicts another, for example TLS off at the edge with an `https` listener;
  - a trusted range is `0.0.0.0/0`.
- **Edge security is enforced by the contract, not by shipped config.**
  - The rules are written once as a contract:
    - only `POST /v1/responses|chat/completions|messages` reach LiteLLM;
    - LiteLLM management paths, `/auth/admin*` and `/internal/*` are 404;
    - admin hosts sit behind `forward_auth /internal/authz`, fail closed, with client `X-KeyConnect-User` stripped;
    - path cleaning (`//`, dot segments, `%2F`);
    - body caps;
    - client-IP handling;
    - log redaction, including the proxy's error log.
  - Because the operator writes the edge, `deploy.sh up` runs `verify` against the setup's public URL after start.
  - A failed contract stops the edge module and marks the deployment failed. There is no override.
  - **BREAKING (spec):** "only 80 and 443 are published" becomes "only what the operator's setup publishes, LiteLLM's port never, checked by `verify`".
- **Application settings, nothing hard-coded in the images.**
  - **Addresses and ports:** service URLs, readiness port `4001`, the Keycloak endpoints and the trusted peers (the API's hostname `proxy` today) are settings.
  - **Hostnames, limits and timing:** admin hostnames, body caps and timeouts are settings.
  - **Public URL:** split from the edge listener, which fixes the redirect loop behind a TLS-terminating front.
  - **Trusted ranges:** the default stays "trust none".
- **Example docs cover every type.**
  - `docs/deploy/examples/` has one worked example per deployment type. Each has:
    - copy-ready module directories and a setup file;
    - a page with when to use it;
    - a Mermaid diagram;
    - the settings to fill in;
    - the proxy config (Caddy, Traefik labels/dynamic config, nginx).
  - **Edge examples:**
    - `single-host`: Caddy at the edge with ACME. Equal to today's stack.
    - `own-certs`
    - `behind-traefik`
    - `behind-caddy`
    - `behind-load-balancer`
    - `traefik-edge`: Traefik implements the contract.
    - `caddy-edge-import`: the operator's Caddy imports a `keyconnect.caddy` snippet, plus the required global lines.
    - `nginx-edge`
  - **Data and identity examples:**
    - `external-postgres`
    - `external-redis`
    - `external-keycloak`: SPI, theme, realm via `realm-sync`.
    - `all-external`
  - **Scale and environment examples:**
    - `litellm-replicas`
    - `no-backup`
    - `staging`: internal CA, loopback.
    - `test`: used by CI and `test-stack.sh`.
  - Each example is deployed in CI with `deploy.sh` and must pass `verify`. Docs that fail CI block the release.
- **Compatibility.**
  - `deploy.sh migrate` writes the operator's own modules and setup from an existing `.env`. The result is equal to the `single-host` example, written into the operator's directory, not shipped as a default.
  - `KEYCONNECT_SCHEME`, `KEYCONNECT_HTTPS_PORT` and `KEYCONNECT_TLS_LOCAL_CERTS` map to the new settings.
  - The old `install.sh` and `upgrade.sh` names print where to go next for one release.

## Capabilities

### New Capabilities
- `deployment-modules`: The generic deployment script and the module and setup format. Covers:
  - the commands;
  - the manifest schema and its validator;
  - slot resolution and its errors;
  - preflight checks;
  - mandatory `verify` after `up`;
  - `migrate`;
  - the rule that a release ships no compose file, proxy config, module or setup.
- `server-configuration`: The settings the application images read. Covers:
  - service addresses;
  - readiness port;
  - public URL vs listener;
  - hostnames;
  - limits;
  - trusted proxies;
  - defaults and mapping of old variables.
- `edge-route-contract`: The proxy-independent edge security contract and its conformance suite. Covers what every edge must enforce, how `verify` runs against any base URL, and that a failed contract blocks the deployment.
- `deployment-examples`: The example set in `docs/deploy/examples/`. Covers:
  - which deployment types must have an example;
  - what each example page contains;
  - that every example is deployed and verified in CI before release.

### Modified Capabilities
- `release-deployment`: Modifies these requirements:
  - "One Docker Compose stack": becomes images, script and contract, with the stack defined by operator modules.
  - "Three hosts with TLS": the TLS source and hostnames belong to the operator's edge, checked by the contract.
  - "Keycloak hostname topology": the admin hostname is a setting.
  - "Break-glass and first admin": the published ports are whatever the setup publishes, LiteLLM's never.
  - "Operator updates by version bump", "Rollback guarded by backups", "Signed images" and "Deploy after release": `deploy.sh upgrade` and `deploy.sh backup` replace `ops/upgrade.sh`.
  - "Health checks and logs": status comes from `deploy.sh status`, also for operator modules.
  - "Path routing on the main host", "Management paths blocked on the main host", "Auth gate on admin hosts" and "Proxy access logs redact query strings": these now refer to the edge contract.
- `web-security`:
  - **Renamed:** "Caddy forward_auth gates the admin hosts" becomes "Edge auth gate guards the admin hosts"; "Client IP comes from Caddy" becomes "Client IP comes from the edge".
  - **Modified to bind to the edge contract:** these two, plus "Every route belongs to exactly one route class", "Model routes use an API key and bypass keyconnect-api", "Encoded slashes are accepted only in model ids", "Internal routes are unreachable from outside", "Break-glass and bootstrap access are documented" and "Logs contain no content or secrets".
  - **Trusted proxies:** configurable for both the edge and the API.
- `litellm-admin`: Modifies "LiteLLM admin site runs unchanged on its own subdomain" and "Three hosts" so admin hostnames are settings. Modifies "Auth gate only on the admin hosts", "Internal paths not exposed", "Trusted proxies are an operator setting", "Break-glass and bootstrap access" and "Management paths blocked on the main host" to refer to the edge contract.
- `identity`: In the event-listener requirement, the edge (not "Caddy") answers 404 for `/internal/*`. Adds the prerequisites for an external Keycloak.
- `gateway-runtime`: In "Replica not ready without the ledger", the edge health-checks the readiness endpoint, whose port is a setting.

## Impact

- **Ops:**
  - **New:** `ops/deploy.sh`, and the module schema and validator.
  - **Moved into `docs/deploy/examples/`:** `ops/compose*.yaml`, `ops/caddy/Caddyfile`, `ops/.env.example`, `install.sh`, `upgrade.sh`, `staging.sh`, `restore-check.sh`.
  - **`ops/test-stack.sh`:** deploys the `test` example through `deploy.sh`.
  - **Release bundle:** contains no ready-to-run stack.
- **API:** `server/api/src/keyconnect_api/security/ratelimit.py` (trusted peers setting), and any code that assumes compose hostnames.
- **Plugin:** readiness port and ledger Redis URL come from settings.
- **CI and tests:**
  - every example is deployed and verified;
  - `tests/release` checks the bundle has the script, schema and contract suite and no stack;
  - `tests/conformance` and the edge checks in `tests/integration` take a base URL;
  - `.github/workflows/deploy.yml` uses `deploy.sh` with the deployment repository's own setup.
- **Docs:**
  - **`docs/deploy.md`:** module format, writing a module, settings reference, how `verify` works.
  - **New:** `docs/deploy/examples/`, with an index that helps the operator choose.
  - **`ops/AGENTS.md`:** updated.

## Risks

- **Operators write the security-critical edge.** Mitigation: the contract is mandatory, and `verify` runs on every `up` and `upgrade` and blocks on failure. Example pages show the exact config.
- **No ready-to-run default makes the first install longer.** Mitigation: the `single-host` example is copy-ready, and `migrate` builds it from an `.env`.
- **Example drift.** Mitigation: every example is deployed and verified in CI and gates the release.

## Discipline Skills

- `security-hardening`: the operator-written edge, the contract, trusted proxies, TLS.
- `doubt-driven-review`: this removes the shipped stack and changes the release artifact and operator entry point before it stands.
- `observability-instrumentation`: `check`/`plan`/`verify` output and errors that name the module and setting to fix.
