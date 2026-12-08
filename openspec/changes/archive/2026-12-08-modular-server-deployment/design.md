# Design

## Context

See `proposal.md` (Why) and the specs in this change for requirements. Current state that shapes the approach:

- **Hard-coded stack layout.** The stack is fixed in `ops/compose.yaml` plus the `compose.prod|staging|test.yaml` overlays. `ops/install.sh` hard-codes the `COMPOSE_FILE` list, and `ops/upgrade.sh` verifies, backs up and pulls.
- **Compose names in config.** Service addresses are written as compose names inside compose environment blocks (`postgres:5432`, `redis-kc:6379`, `keycloak:8080`, `litellm:4000`, `keyconnect-api:8000`).
- **Fixed proxy hostname in the API.** `security/ratelimit.py` trusts `X-Forwarded-For` only from the resolved hostname `PROXY_HOST = "proxy"`.
- **Fixed readiness port.** The plugin answers readiness on fixed port 4001.
- **Edge rules live only in the Caddyfile.** The eight edge rules exist only in `ops/caddy/Caddyfile` (global options + snippets). They are tested by `tests/integration/test_websec_caddy.py` (raw request targets, query-free logs) and `test_local_trust.py`.
- **Release bundle.** It is built by the release workflow: `release.env`, compose files, Caddyfile, `install.sh`, `upgrade.sh`, optional offline image tarball.
- **Constraint: LiteLLM stays unmodified.** Only settings and the plugin change on the LiteLLM side.
- **Constraint: operator hosts.** Operator hosts are Linux with Docker. We cannot assume anything else is installed beyond a POSIX shell and Python 3 (present on every mainstream server distribution).

## Goals / Non-Goals

**Goals:**
- **No architecture in the engine.** The deploy engine has no architecture knowledge at all. Every service, network, port and proxy comes from operator-owned module files.
- **Runtime-neutral modules.** A module can drive Docker Compose, systemd, an existing managed service or a hand-run proxy. The engine only sees a manifest and hooks.
- **Same edge contract test everywhere.** One test suite proves the edge contract for any proxy. CI, `deploy.sh verify` and the examples use the same suite.
- **Zero-surprise migration.** A migrated operator's stack is byte-for-byte the same as before, apart from the moved files.

**Non-Goals:**
- **No Kubernetes/Helm example in this change.** The module format allows it (hooks are just executables), but there is no example and no CI job for it.
- **No GUI or interactive wizard.** `check`/`plan` output is the operator's feedback.
- **No secret manager integration.** Settings stay in `.env`/Docker secrets, as today. A module hook may fetch secrets itself.
- **No change to LiteLLM, Keycloak or application behaviour.** The only behaviour changes are the settings named in `server-configuration`.

## Decisions

### D1. Engine in Python 3.11+, standard library only, launched by `deploy.sh`
`ops/deploy.sh` is a POSIX launcher. It checks `python3 >= 3.11` and runs the engine package `ops/deploy/` (stdlib only: `tomllib`, `json`, `subprocess`, `http.client`, `ssl`, `ipaddress`).
- **Why:**
  - The engine does real work: parse the manifest and setup, topologically sort slots, validate a schema, run the HTTP conformance probes.
  - In POSIX sh that is fragile and untestable.
  - The project is already Python (uv workspace, pytest).
  - Stdlib-only means nothing to install on the host and nothing to verify beyond the bundle checksum.
- **Alternatives:**
  - **POSIX sh + `jq`/`yq`:** extra host dependencies, and hard to unit-test.
  - **Engine as a container image:** hooks must act on the host (systemd, the operator's proxy reload, ports), and running them through a mounted Docker socket gives the engine root-equivalent reach for no gain.
  - **Go binary:** a new toolchain and per-arch builds for a script that runs a few times a year.

### D2. Manifest and setup files in TOML
- **Module manifest:** `module.toml` in each module directory.
- **Setup file:** `setup.toml`, which lists module directories (paths relative to the setup file) and setting overrides.
- **Secrets:** stay in `.env`, referenced by name and never written into TOML.
- **Why TOML:** `tomllib` is stdlib. It is unambiguous, unlike YAML's implicit typing (`no`, `0755`), and comments are allowed for the example docs.
- **Alternatives:**
  - **YAML:** needs PyYAML on the host.
  - **JSON:** no comments, poor for hand-written docs.
  - **`.env` only:** no structure for slots and hooks.
- **Schema:** the module schema ships as `ops/deploy/module.schema.json`, for docs and editors. The engine validates with a small built-in checker that implements exactly the keywords the schema uses (type, required, enum, pattern, additionalProperties false), so the stdlib-only rule holds.

### D3. Modules are manifest + executable hooks. The engine has no runtime adapters.
A module declares:
- `provides` / `requires` slots;
- `settings` (name, default, required, secret);
- `env` (how slots and settings become its environment);
- hooks: `preflight`, `up`, `down`, `status`, `logs`, `backup`.

Each hook is an executable path inside the module. The engine runs hooks with the resolved environment and a working directory in the module.
- **Hook contract:**
  - exit 0 means success;
  - `status` prints JSON `{"healthy": bool, "detail": str}`;
  - `logs` prints log lines since a timestamp.

**Compose is not special.** The examples' modules call `docker compose -p <project> -f fragment.yaml up -d --wait` inside their `up` hook.
- **Why:** this is the only way the script truly "codes no architecture". Adding systemd, Swarm, Kubernetes or a cloud LB is a new module with no engine change, which is the requirement *Script codes no architecture*.
- **Alternatives:**
  - **Built-in `compose` runtime with fragment merging:** simpler examples, but it bakes Docker Compose into the engine.
  - **Plugin classes in Python:** operators would have to write Python.

**Compose ownership.** One example module per service keeps one compose fragment. All fragments in a setup share a compose project name and network, both settings of the setup. Each module's `up` therefore attaches to the same project, and `docker compose` itself merges the services.

### D4. Slots are named string values; ordering comes from them
- **What a slot is:** a dotted name (`db.keyconnect.url`, `api.url`, `litellm.urls`, `keycloak.internal_url`, `edge.peers`, `edge.public_url`, `route-contract`) whose value is a string. A provider sets it from its settings (template `${SETTING}`). A setting in `setup.toml` can fill a slot directly, so an external service needs no module, just a value.
- **Ordering:** the engine builds the graph from `requires` → `provides` and starts modules in topological order. `down` runs in reverse order.
- **Errors:** cycles, unfilled slots and double providers are `check` errors naming slot and modules.
- **Why:** the ordering falls out of the declarations. No `depends_on` list is duplicated across modules, and "external service = one line in the setup" keeps the external examples small.
- **Alternative:** explicit `after = [...]` lists. Rejected: they duplicate the data dependency and drift.
- **Addendum (6.2): late references.** Some services reach each other only after start: LiteLLM loads the
  model cost map from keyconnect-api at start, while keyconnect-api calls LiteLLM later; Keycloak posts events to
  keyconnect-api, which needs Keycloak. With every `${slot:...}` an ordering edge, these are cycles. A second
  template form, `${late:slot}`, reads the value without an edge. The edge stays explicit in the module that
  needs the other at start.

### D5. Settings: one namespace, old names mapped in the engine
- **Settings** are `KEYCONNECT_*` environment variables, listed with their defaults in `server-configuration`.
- **Old names:** the engine maps the old variables (`KEYCONNECT_SCHEME`, `KEYCONNECT_HTTPS_PORT`, `KEYCONNECT_TLS_LOCAL_CERTS`) to the new ones before resolution. It warns once, and fails if both forms are set.
- **Images read only the new names.**
- **Why:** the mapping lives in one place for one release and is deleted afterwards. Images stay simple.
- **Alternative:** images read both names. Rejected: two code paths in three images for one release.

### D6. Application changes are limited to reading settings
- **keyconnect-api (`ratelimit.py`):**
  - `PROXY_HOST` becomes `KEYCONNECT_EDGE_PEERS`: hostnames and/or CIDRs of the KeyConnect edge, filled from slot `edge.peers`. Hostnames are re-resolved every 60 s, as today.
  - `KEYCONNECT_TRUSTED_PROXIES` covers the operator's front proxies.
  - `X-Forwarded-For` is read only from a peer in either list. The client IP is the right-most address in the chain that is in neither list. This works whether the edge replaces the header (Caddy, nginx) or appends the trusted peer (Traefik), per `docs/research/spikes/edge-traefik.md`.
  - A missing required address fails at start-up: the existing settings loader is extended, with no fallback to compose names.
- **Plugin:** readiness port from `KEYCONNECT_READY_PORT` (default 4001). The ledger URL is already `KEYCONNECT_REDIS_URL`.
- **Keycloak:** `KC_HOSTNAME`/`KC_HOSTNAME_ADMIN` from the public URL and the admin-host settings. `KEYCONNECT_EVENTS_URL` from slot `api.url`.
- **LiteLLM:** `GENERIC_*` endpoints from `keycloak.internal_url`, and DB/Redis URLs from slots. These are LiteLLM's own environment variables, so LiteLLM itself is unchanged.
- **Public URL:** `KEYCONNECT_PUBLIC_URL` replaces scheme + domain + HTTPS port everywhere public links are built (gate admin origin, cookies, issuer). The edge listener scheme is a separate edge-module setting.

### D7. The Caddyfile becomes `keyconnect.caddy`: site snippets plus documented global lines
The current Caddyfile splits in two:
- `docs/deploy/examples/_shared/caddy/keyconnect.caddy`: the importable snippets `keyconnect_main`, `keyconnect_litellm_admin`, `keyconnect_kc_admin`, `keyconnect_access_log`, taking upstreams and limits as snippet args or env placeholders;
- a short documented global block: error-log redaction, `trusted_proxies`, `admin off`.

The `single-host` example's Caddyfile is the global block plus three site blocks that import the snippets. The `caddy-edge-import` example shows the same imports in an operator's existing Caddyfile.
- **Why:** one source for the Caddy rules, used by both Caddy examples, so they cannot drift.
- **Alternative:** a full Caddyfile per example. Rejected: copy drift.

### D8. Conformance suite: black-box probes, upstream told apart by fingerprint
- **What it is:** `ops/deploy/verify/` grows from `tests/integration/test_websec_caddy.py` and `test_local_trust.py`. It is stdlib `http.client` with raw request targets, so `//`, `..` and `%2F` reach the edge unnormalised.
- **Inputs:** public URL, admin hostnames, optional `--resolve host:ip`, and the edge module's `logs` hook.
- **How it tells the upstream apart without credentials:**
  - LiteLLM's own unauthenticated `/v1/*` 401 has its JSON error shape and no KeyConnect header;
  - keyconnect-api refusals use the frozen envelope (`keyconnect_*` error type, `x-keyconnect-origin: gateway`, `errors.py`);
  - Keycloak's `/auth/realms/keyconnect/.well-known/openid-configuration` is recognisable;
  - a 404 the edge generates carries none of these.

  So "reached LiteLLM / api / nothing" is decidable without any key.
- **Log checks:** send a canary query string and canary credential headers, then read the edge module's `logs` since the probe start, and assert that no canary appears.
- **Port exposure check:** probe LiteLLM, readiness, Postgres and Redis ports on every address the public hostname resolves to. This is documented as a best-effort check from the host's view.
- **Gate checks:**
  - an admin host without a session must not reach the upstream fingerprint;
  - a forged `X-KeyConnect-User` must not either;
  - with keyconnect-api stopped (CI only, via the module's `down` hook on a test setup), the admin hosts must refuse.
- **Where it runs:** CI (`tests/conformance` imports the same package, so pytest wraps it), and `deploy.sh verify`.
- **Why black-box:** this is the only way to judge an edge we did not write, which is the requirement *Conformance suite against any base URL*.
- **Alternative:** checking the proxy config. Impossible across proxies.

### D9. `up` = preflight → up hooks → health wait → verify → on failure stop edge
- **Sequence:**
  1. Run every module's `preflight` (first failure stops everything).
  2. Run `up` hooks in topological order.
  3. Poll `status` until every module is healthy, or a timeout setting expires.
  4. Run `verify`.
  5. If the contract fails, run the `down` hook of every module that provides `route-contract`, print each failed rule with its request, and exit non-zero.
- **`upgrade`:** cosign verify → `backup` hooks (or an explicit `--no-backup` confirmation when no module provides `backup`) → the `up` sequence with the new version.
- **Why stop only the edge:** stopping the data services on a contract failure would risk data and gives no security gain. With the edge down, nothing is reachable.

### D10. Examples are the test fixtures: CI deploys every example
- **Layout:** `docs/deploy/examples/<type>/` holds `setup.toml`, its modules (or `../_shared/...` references), `README.md` with a Mermaid diagram, and any proxy config.
- **Matrix:** a CI job runs one example per leg:
  1. `deploy.sh up` with a CI `.env`;
  2. `deploy.sh verify`;
  3. `down`.
- **Simulating outside infrastructure:** external-service examples get their "outside" infrastructure from a CI-only fixture module that is not part of the example: a Postgres, a Redis and a Keycloak started separately; Traefik/Caddy/nginx/HAProxy fronts as containers.
- **Test-stack slots:** the `test` example replaces the overlay that `ops/test-stack.sh` passes today. `test-stack.sh` keeps its slot isolation (project name, ports) by setting the setup's project and port settings.
- **Release gate:** the release workflow requires the matrix to pass.
- **Why:** docs that are executed cannot rot, and the `test` example keeps L2 tests on the same path operators use.

### D11. `migrate` copies the `single-host` example and fills it from `.env`
`migrate <target-dir>` copies `docs/deploy/examples/single-host/` from the bundle into the target, refusing if the target holds a setup. It writes the values from the old `.env` into `setup.toml` settings and keeps `.env` for secrets.
- **Old variables:** `KEYCONNECT_SCHEME`, `KEYCONNECT_HTTPS_PORT` and `KEYCONNECT_TLS_LOCAL_CERTS` are translated into the new settings.
- **Replicas:** `compose.replicas.yaml`, if present, becomes the `litellm-replicas` module settings.
- **Same project name:** the compose project name is set to the old one, so volumes (`pgdata`, `redis-kc-data`, `caddy-data`, …) are reused and nothing is re-created.

### D12. Release bundle layout
- **Contents:**
  - `deploy.sh`;
  - `deploy/` (engine, `module.schema.json`, `verify/`);
  - `docs/deploy/examples/`;
  - `release.env`, `SHA256SUMS`;
  - the optional offline image tarball;
  - `install.sh` and `upgrade.sh` stubs that print the redirect.
- **What `tests/release` asserts:**
  - the bundle contents;
  - no compose file or proxy config outside `docs/deploy/examples/`;
  - `deploy.sh` without a setup exits non-zero.

## Risks / Trade-offs

- **[Traefik or nginx may not express a rule natively]** Spikes done (`docs/research/spikes/edge-traefik.md`, `edge-nginx.md`). Every blocking rule is native. Three differences were resolved by amending the contract (decision 1.3): `//` may be refused with 404 instead of collapsed; the client IP is derived right-most-untrusted, so an appended chain is fine; edge logs need no path, only no query or credentials. Traefik needs ≥ 3.8 (`ipAllowList.rejectStatusCode`); nginx needs `error_log … crit` and raw `proxy_pass` (no `$uri`).
- **[Original candidates]** Dot-segment 404 vs normalise, `%2F` 400 except under `/v1/models/`, error-log header redaction.
  - **Mitigation:** the first tasks are spikes against Traefik v3 (`sanitizePath`, `encodedCharacters`, `buffering.maxRequestBodyBytes`, `headers` middleware, access-log `headers.defaultMode: drop`) and nginx.
  - **Fallback:** if a rule cannot be expressed, the example puts a minimal guard in front of the upstreams: the bundled Caddy module in `behind-*` form. The example page says so. The contract is never weakened.
- **[An operator-written edge is security-critical]**
  - **Mitigation:** verify runs on every `up`/`upgrade` and has no skip switch; on failure the edge is stopped.
  - **Residual risk:** the operator changes their proxy later without running `deploy.sh`. Documented: run `deploy.sh verify` after any proxy change. `verify` changes nothing, so it can also run from cron.
- **[Black-box fingerprints could change with a LiteLLM upgrade]**
  - **Mitigation:** fingerprints live in one module with their own L1 tests against recorded responses.
  - **Detection:** the conformance CI on every release catches a change.
- **[Port-exposure probing from the host is not an outside view]**
  - **Mitigation:** documented as best effort. The examples bind internal services to no host port, and `plan` lists every published port.
- **[Python 3.11 not present on an older host]**
  - **Mitigation:** `deploy.sh` checks it and prints the install hint. Python 3.11 ships with Debian 12, Ubuntu 23.04+ and RHEL 9.2+.
- **[First install is longer without a default]**
  - **Mitigation:** the `single-host` example is copy-ready (copy the directory, fill in `.env`). `migrate` covers existing installs.
- **[Hooks execute operator code]** That is the point of the design, and the operator owns the host. The engine runs hooks without a shell (`subprocess` with an argv list) and passes secrets via the environment only, never on argv.

## Migration Plan

1. **Release N:**
   - ships the engine, the examples, the `install.sh` and `upgrade.sh` stubs, and the images reading the new settings;
   - the compose files in `ops/` are removed from the bundle;
   - release notes: `./deploy.sh migrate ./site && ./deploy.sh upgrade ./site/setup.toml`.
2. **Operator:**
   1. extract the bundle;
   2. run `migrate`;
   3. run `plan`, which shows the same services, ports and volumes as before;
   4. run `upgrade`: backup, then the new images, then verify.
3. **Rollback:** extract the previous bundle and run its own `upgrade.sh` with the old `.env`. The old bundle still has its compose files, and `migrate` reused the same project name and volumes.
4. **Release N+1:** remove the stubs and the old-variable mapping.

## Open Questions

- **Example pages:** one page per example, or grouped pages for the four `external-*` examples. This is presentation only; the examples and CI legs are the same either way.
- **Fingerprint for future proxies:** whether `verify` should also accept an optional, operator-supplied fingerprint for upstreams behind non-standard error pages (some corporate proxies rewrite 4xx bodies). Add if a real operator hits it; the contract does not change.
