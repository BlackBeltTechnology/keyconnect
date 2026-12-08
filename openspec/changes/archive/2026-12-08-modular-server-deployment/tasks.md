# Tasks

## 1. Edge spikes

- [x] 1.1 Spike Traefik v3 against every edge-route-contract rule:
  - `sanitizePath`;
  - `encodedCharacters` (`%2F` 400 except `/v1/models/`);
  - dot-segment 404;
  - forwardAuth fail-closed with `X-KeyConnect-User` stripped;
  - `buffering.maxRequestBodyBytes`;
  - trusted IPs for forwarded headers;
  - access and error log header/query drop.

  Record the result per rule, the Traefik version and any fallback (design D8 risk) in `docs/research/spikes/edge-traefik.md`. Verify: each rule is marked expressible/not, with the config snippet that proves it.
- [x] 1.2 Spike nginx against the same rules. Record in `docs/research/spikes/edge-nginx.md`. Verify the same way as 1.1.
- [x] 1.3 Decide the fallback for any rule a spike marks inexpressible (bundled Caddy guard behind that proxy, per design Risks). Note it in the spike docs. Verify: no contract rule is left without an implementation path.

## 2. Application settings (server-configuration)

- [x] 2.1 Write failing L1 tests for keyconnect-api client IP:
  - `X-Forwarded-For` read only from `KEYCONNECT_EDGE_PEERS` (hostnames re-resolved every 60 s, CIDRs) or `KEYCONNECT_TRUSTED_PROXIES`;
  - client IP = right-most chain address in neither list (replaced and appended chains, spoofed left entries);
  - the default trusts no one;
  - the hostname `proxy` is no longer special.

  Then replace `PROXY_HOST` in `security/ratelimit.py`. Verify: `uv run pytest server/api -k client_ip` passes.
- [x] 2.2 Make keyconnect-api fail at start, naming the setting, when a required address (database, ledger Redis, LiteLLM, Keycloak internal URL) is missing. There must be no fallback to compose names. Verify: L1 test for each missing setting, and `grep` finds no compose hostname default in `server/api/src`.
- [x] 2.3 Introduce `KEYCONNECT_PUBLIC_URL`. Build issuer, gate admin origin, cookie `Secure` and public links from it and from the admin hostname settings (`KEYCONNECT_LITELLM_ADMIN_HOST`, `KEYCONNECT_KC_ADMIN_HOST`, defaults `gateway.`/`kcadmin.` + domain). Verify: L1 tests for a custom admin host and for https public + http listener (no redirect).
- [x] 2.4 Plugin readiness port from `KEYCONNECT_READY_PORT` (default 4001). Verify: L1 test, readiness answers on 4101 and not on 4001.
- [x] 2.5 Edge limits and timing (body caps, upstream timeouts, health interval and timeout) as settings, documented with defaults. Verify: the settings reference lists each with today's value.
- [x] 2.6 Update `server/api/.../security/AGENTS.md`, the plugin `AGENTS.md` rows and the settings reference section in `docs/deploy.md` for 2.1–2.5. Verify: each new setting appears once with default and owner.
- [x] 2.7 Database URLs pass through whole: the async engine (asyncpg) gets the operator's `postgresql://` URL unchanged via an asyncpg connector, so `sslmode`/`sslrootcert`/`sslcert`/`sslkey` work as for psycopg (today `sslmode` raises `TypeError`). Verify: L1 tests against the test Postgres (`sslmode=prefer` connects; `sslmode=require` on a non-TLS server fails naming TLS).
- [x] 2.8 Document what the operator's Postgres must provide (databases `keyconnect`, `litellm`, `keycloak`; their owner roles; optional `litellm_spend_ro` with `SELECT` on `"LiteLLM_SpendLogs"`; version minimum), with the reference SQL from `ops/postgres/init-databases.sh`, in `docs/deploy.md` §11. KeyConnect provisions and backs up nothing itself. Verify: the section lists every URL setting (`KEYCONNECT_DATABASE_URL`, `DATABASE_URL`/`LITELLM_DATABASE_URL`, `KC_DB_URL`, `LITELLM_SPEND_DATABASE_URL`).

## 3. Deploy engine core (deployment-modules)

- [x] 3.1 Scaffold `ops/deploy.sh` (POSIX launcher: checks `python3 >= 3.11`, prints install hint otherwise) and the `ops/deploy/` package (stdlib only). Add `ops/deploy/AGENTS.md`. Verify: `deploy.sh` without arguments prints the command list and exits non-zero; a test asserts the package imports nothing outside the stdlib.
- [x] 3.2 Write `module.schema.json` and the built-in validator (type, required, enum, pattern, additionalProperties). Test first: invalid manifests (missing `provides`, unknown key, bad hook path) fail with module dir + field. Verify: `uv run pytest ops/deploy` passes.
- [x] 3.3 `setup.toml` loading. Running without a setup file exits non-zero, naming the argument and the examples index. Verify: L1 test.
- [x] 3.4 Slot resolution:
  - provider templates `${SETTING}`;
  - setup values fill slots directly;
  - topological order, reversed for `down`;
  - errors for unfilled, double-provided and cyclic slots naming slot and modules.

  Verify: L1 tests for each error and for the order.
- [x] 3.5 Settings consistency checks and old-variable mapping:
  - refuse `0.0.0.0/0` and `::/0`;
  - refuse TLS off with an https listener;
  - map `KEYCONNECT_SCHEME`/`KEYCONNECT_HTTPS_PORT`/`KEYCONNECT_TLS_LOCAL_CERTS` with one warning each;
  - fail when an old and a new variable are both set.

  Verify: L1 tests per server-configuration and deployment-modules scenario.
- [x] 3.6 `check` and `plan`: modules, resolved slots with secrets masked, published ports, start order. Neither may run any hook other than `preflight` (for `check`). Verify: an L1 test with recording fake hooks shows no `up` call and masked secrets in the output.
- [x] 3.7 Document the module format, setup format, slots and commands in `docs/deploy.md`. Verify: the documented minimal module passes `deploy.sh check`.

## 4. Hooks and lifecycle

- [x] 4.1 Hook runner: argv without a shell, secrets only via the environment, working dir = module, `status` JSON parsing, `logs` since a timestamp. Verify: L1 tests with fake modules, including a secret absent from the recorded argv.
- [x] 4.2 `up`: preflight for all modules (stop at the first failure, naming module, check and setting), `up` in order, health wait with a timeout setting. Verify: L1 tests for a port-taken preflight and an unreachable external URL, with the password not printed.
- [x] 4.3 `down`, `status` and `backup` commands. Verify: L1 tests on fake modules (reverse order, JSON status shown).
- [x] 4.4 `upgrade`: cosign verification of every image by digest, then `backup` hooks (or an explicit confirmation when no module provides `backup`), then the `up` sequence. On a signature or backup failure nothing changes. Verify: L1 tests for unsigned image and failed backup, with no `up` hook called.
- [x] 4.5 Document the lifecycle and failure behaviour in `docs/deploy.md`. Verify: the doc lists every command with its exit conditions.

## 5. Conformance suite (edge-route-contract)

- [x] 5.1 Create `ops/deploy/verify/` from `tests/integration/test_websec_caddy.py` and `test_local_trust.py`: stdlib `http.client`, raw request targets, `--resolve`, inputs = public URL + admin hostnames. Verify: L1 tests with a local fake edge.
- [x] 5.2 Upstream fingerprints (LiteLLM 401 shape, keyconnect-api `keyconnect_*` envelope with `x-keyconnect-origin`, Keycloak well-known, edge 404) in one module, with L1 tests on recorded responses. Verify: each fingerprint test passes and a mismatching body is reported as unknown.
- [x] 5.3 Implement every contract rule as a named check:
  - LiteLLM allowlist;
  - management paths;
  - `/internal`;
  - gate (no session, forged header, auth service down in test setups);
  - path cleaning;
  - body caps;
  - client IP;
  - log canaries via the edge module's `logs` hook;
  - port exposure.

  Verify: L2 run against the current stack passes every check.
- [x] 5.4 Negative L2: a deliberately broken edge (forwards `/key/generate`, logs query strings, skips the gate). Verify: each break is reported as its rule with the failing request.
- [x] 5.5 Wire `verify` into `up`/`upgrade`. On failure, run `down` for every `route-contract` provider and exit non-zero. There is no skip option. Verify: L1 test; and an L2 test where the broken edge is stopped after `up`.
- [x] 5.6 Point `tests/conformance` and the edge tests in `tests/integration` at `ops/deploy/verify` so pytest and `deploy.sh verify` share one implementation. Retire the duplicated checks and update `tests/integration/AGENTS.md`. Verify: `KC_STACK_UP=1 uv run pytest tests/integration tests/conformance` passes. Done: `test_edge_contract.py` and `test_websec_caddy.py` run the rules through `kcdeploy.verify`; the duplicated checks are gone. L2 (4 shards + overlays) and conformance pass, apart from failures that also happen on `develop` (listed in run-notes.md).

## 6. Shared Caddy snippet, `single-host` and `test` examples

- [x] 6.1 Split `ops/caddy/Caddyfile` into `docs/deploy/examples/_shared/caddy/keyconnect.caddy` (site snippets, upstreams and limits from settings) and the documented global block (error-log redaction, `trusted_proxies`, `admin off`). Verify: an L2 diff of routing behaviour shows no change on the current stack.
- [x] 6.2 Write example modules (manifest, compose fragment, hooks) for the edge (bundled Caddy), litellm, keyconnect-api, keycloak, postgres, redis, redis-kc, backup and the one-shot jobs, from today's `ops/compose*.yaml`. Every address comes from slots. Verify: `deploy.sh check` passes on them.
- [x] 6.3 `single-host` example (setup, `.env` template, README with Mermaid). Verify: in CI, `deploy.sh up` gives the same services, hosts and published ports as today's prod stack, and `verify` passes. Done: CI leg `single-host` passes locally (check, up, verify 9/9, down); `test_release_compose` asserts the services, hosts and ports of the old prod stack.
- [x] 6.4 `test` example. Switch `ops/test-stack.sh` to deploy it through `deploy.sh` with slot isolation (project name, ports). Verify: the full L2 and conformance run passes on slot 1 and on two slots in parallel. Done: `ops/test-stack.sh N` deploys `test` through deploy.sh; L2 and conformance ran on slots 2, 3, 5 and 6 at once.
- [x] 6.5 `staging` example (internal CA, loopback, port 8443) replacing `ops/staging.sh` deployment logic. Verify: sign-in, MFA gate, Keycloak console, LiteLLM SSO and `/v1/models` over TLS on `kc.localhost:8443`, as in docs/deploy.md section 9. Done: `ops/staging.sh up` deploys `staging`, verify 9/9; over TLS on kc.localhost:8443: config 200, OIDC 200, gateway and kcadmin gate 302, `/v1/models` 401 without a key. The browser sign-in with MFA was not repeated by hand (the L3 suite covers it).

## 7. Edge examples

Each example ships `setup.toml`, its modules and proxy config, and a README with when to use it, a Mermaid diagram and the settings to fill in, with placeholders only. Each is verified by a CI leg that runs `deploy.sh up` + `verify`.

- [x] 7.1 `own-certs` (operator cert files). Verify: CI leg passes with a test CA. Done: leg passes locally with the CI test CA.
- [x] 7.2 `behind-traefik` (Traefik in front, shared network, TLS off, trusted proxies). Verify: CI leg passes and two clients behind Traefik are rate-limited separately. Done: leg passes locally, two clients rate-limited separately. Found and fixed: Traefik's entry point must pass raw paths (`sanitizePath=false`, `allowEncodedSlash`), and the dynamic file now carries the body caps.
- [x] 7.3 `behind-caddy` (operator Caddy in front). Verify: CI leg passes. Done: leg passes locally.
- [x] 7.4 `behind-load-balancer` (HAProxy container standing in for a cloud LB). Verify: CI leg passes and the client IP comes from the LB header. Done: leg passes locally; the client IP in the API log is the client's, not the LB's (fixed: `haproxy.cfg` target variable and start before the edge resolves).
- [x] 7.5 `traefik-edge` (Traefik implements the contract, using the 1.1/1.3 findings). Verify: CI leg passes with every rule green. Done: leg passes locally, 9/9 rules.
- [x] 7.6 `caddy-edge-import` (operator Caddyfile importing `keyconnect.caddy` + global lines, minimum Caddy version stated). Verify: CI leg passes, and a leg without the global error-log lines fails `verify`. Done: both legs pass locally (with the global lines: 9/9; without: verify fails).
- [x] 7.7 `nginx-edge` (using the 1.2/1.3 findings). Verify: CI leg passes. Done: leg passes locally, 9/9 (fixed: the gate's 302 through `auth_request`, gate timeouts, cert mount).

## 8. Data, identity, scale examples

- [x] 8.1 Add the keycloak external preflight: `keyconnect-events` listener present, theme present, `/auth` path, path to keyconnect-api. Each failure names the doc page. Verify: L1/L2 tests for the missing SPI. Done: `keycloak-external` preflight (runs in a container on the setup network); the without-listener leg fails `check` naming `keyconnect-events`.
- [x] 8.2 `external-postgres`, `external-redis` and `external-keycloak` examples, with CI-only fixture modules providing the outside services. Verify: CI legs pass; no bundled container of the replaced service runs. Done: legs pass locally; no bundled postgres/redis/keycloak container runs in them.
- [x] 8.3 `all-external` example. Verify: CI leg passes with only KeyConnect application containers and the edge running. Done: leg passes locally.
- [x] 8.4 `litellm-replicas` and `no-backup` examples. Verify: CI legs pass; readiness gating holds with a custom ready port (gateway-runtime scenario); `upgrade` on `no-backup` asks for confirmation. Done: legs pass locally; `upgrade` without a backup module needs `--no-backup` (L1 + leg).
- [x] 8.5 `docs/deploy/examples/README.md` index (choose by existing proxy, TLS owner, managed services) with a Mermaid decision diagram. Verify: every example directory is linked, and a CI check fails if an example is missing from the index or the deployment-examples list. Done: `test_index_links_every_example_and_the_spec_lists_them`.

## 9. Migration

- [x] 9.1 `migrate <dir>`: copy `single-host`, fill it from `.env`, translate the old variables and `compose.replicas.yaml`, keep the compose project name. Refuse if a setup already exists. Verify: L1 tests for refuse and translation.
- [x] 9.2 L2 migration test: deploy today's 0.8 stack with data, run `migrate`, `plan`, `upgrade`. Verify: same services, hosts, ports and volumes; data present; `verify` passes. Done (local, run-notes.md): the published 0.1.8 bundle + offline set via its `install.sh` (internal CA, loopback), a marker row; a 0.2.0 bundle built from this branch: `migrate`, `plan`, `upgrade`: backup first, same project and volumes, marker and Keycloak users present, every service 0.2.0 healthy, verify 9/9. Found and fixed: `migrate` ignored the project `name:` of the old compose files, and an internal-CA install did not set `KEYCONNECT_VERIFY_CA`/`_CONNECT`.
- [x] 9.3 Rollback test: after 9.2, extract the previous bundle and run its `upgrade.sh`. Verify: the old version runs healthy on the same volumes. Done (local): the 0.1.8 bundle's `install.sh up` on the migrated volumes: every service 0.1.8 healthy, data present.
- [x] 9.4 Replace `install.sh`/`upgrade.sh` with stubs that print the `migrate`/`upgrade` commands and exit non-zero. Write the release-notes migration section. Verify: L1 test of the stubs; the release-notes text lists the commands. Done: stubs in the bundle (`test_release_server_bundle`), migration section in the release notes (`test_release_workflows`).

## 10. Release, CI and removal of the shipped stack

- [x] 10.1 Release bundle: `deploy.sh`, `deploy/` (engine, schema, verify), `docs/deploy/examples/`, `release.env`, `SHA256SUMS`, optional offline tarball, stubs. Verify: `tests/release` asserts the contents, no compose/proxy config outside `docs/deploy/examples/`, and `deploy.sh` without a setup exits non-zero. Done: `test_release_server_bundle` (contents, no compose/proxy config outside the examples, `deploy.sh` without a setup exits 2).
- [x] 10.2 CI matrix job deploying every example with `deploy.sh up` + `verify` + `down`. Make the release workflow depend on it. Verify: a deliberately broken example fails the release run. Done: `_examples.yml` (16 legs, images built once) runs in CI and gates `publish`; all 16 legs green on CI (PR #1) and on the release dry run. The "deliberately broken example" check is the `caddy-edge-import_without_the_global_error_log_lines_fails` leg (a broken edge must fail verify) plus `test_examples_matrix_covers_every_leg_and_gates_the_release`.
- [x] 10.3 `.github/workflows/deploy.yml` uses `deploy.sh upgrade` with the deployment repository's setup and runs `verify`. The Hetzner part stays inert as today. Verify: a dry run on a test release. Done: dry run on release 0.1.8 (run 48150420339, `apply` off): every image's cosign signature verified; the `apply` job (deploy.sh upgrade + verify on the self-hosted runner) stays inert until a deployment repository and runner exist.
- [x] 10.5 Restore drill on the new path: `restore-check.sh` restores the latest dump set into a throwaway Postgres started from the backup module's image (no `compose.restore-check.yaml`), with `deploy.sh`'s compose project and backup path. Verify: the monthly CI restore drill and `tests/integration/test_release_restore*.py` pass on a deploy.sh stack.
- [x] 10.6 Offline installs: the bundle's `images.lock` lists every image of the `single-host` example (KeyConnect by digest, third party as pinned in `_shared/modules`); `deploy.sh` gets `KEYCONNECT_OFFLINE_IMAGES=<tarball>`: preflight checks it against `SHA256SUMS`, `up`/`upgrade` load it and pull nothing. Verify: L1 test of the check; the release workflow's offline smoke job installs `single-host` from the bundle with the image set and no network. Done: release dry run (run on PR #1, version 0.2.0) installed single-host offline from the bundle and the amd64 image set on an emptied Docker (classic image store): checked against SHA256SUMS, loaded, nothing pulled, verify passed; L1 tests for the set check, offline upgrade and the tag override.
- [x] 10.7 Release workflow on the new path: server bundle job (10.1 layout), offline image sets from the new `images.lock`, the server smoke job runs `deploy.sh up` + `verify` from the extracted bundle, and the release depends on the examples matrix (10.2). Verify: `tests/release/test_release_workflows.py` updated and passing; `actionlint` clean. Done: `test_release_workflows.py` passes, actionlint clean. The offline smoke now runs in the amd64 `server-images` leg (no separate `server-smoke` job).
- [x] 10.4 Remove `ops/compose*.yaml`, `ops/caddy/`, `ops/.env.example` and `ops/staging.sh` deployment logic (now examples). Update `ops/AGENTS.md`, `AGENTS.md` Commands and `docs/deploy.md`. Verify: `grep` finds no reference to removed files outside the archive and release notes; the full L1/L2/L3 suites pass. Done: the files are removed and the docs rewritten; the grep is clean. Suites: L1 passes; L2/L3 pass apart from failures that also happen on `develop` (run-notes.md).

## 11. Integration checks

- [x] 11.1 Security review (`security-hardening`) of the engine (hook execution, secret handling, `0.0.0.0/0` refusal) and the edge contract coverage against `edge-route-contract`. Verify: findings fixed or recorded, with no open high finding. Done: review-security.md. Both High findings (preflight before signature check; KEYCONNECT_OFFLINE bypass) and M3-M7 fixed with tests; M1 (GPG check of the offline SHA256SUMS: no GPG key configured yet) and M2 (run by verified digest) recorded open. No open High finding.
- [x] 11.2 `doubt-driven-review` of the removal of the shipped stack and the release bundle change before 10.4 lands. Verify: the review notes are in the change folder. Done: review-doubt.md (5 claims; every blocking finding fixed with a test: offline upgrade, offline digests, .env comments and `k1:`, IPv6 binds, migrate replicas/cosign/overlay, stale references + a grep test).
- [ ] 11.3 End-to-end on a clean VM: copy `behind-traefik`, fill `.env`, run `up` next to an existing Traefik on 443. Verify: install succeeds without port conflicts, `verify` passes, and the web client, desktop sign-in and `/v1/messages` work. Open (needs a VM): covered in part by the `behind-traefik` leg on a fresh CI runner (deploy next to a running Traefik on the published port, verify 9/9, per-client rate limits); the desktop sign-in and `/v1/messages` through it were checked on the local stack (live pi run), not on a VM.
- [x] 11.4 `openspec validate modular-server-deployment --strict` and the code-review / code-quality gates. Verify: all pass. Done: strict validate, ruff, actionlint and shellcheck are clean.

## Workflow follow-up

- [x] Done at archive (2026-12-08): edited the Purpose of `openspec/specs/release-deployment/spec.md` ("single Docker Compose stack") and `openspec/specs/web-security/spec.md` ("the Caddy auth gate") to describe the modular deployment and the edge.
- [x] Archived 2026-12-08; `openspec validate --specs` passes (new warnings are long-requirement warnings only).
