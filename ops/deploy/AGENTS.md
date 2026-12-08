# ops/deploy

Deployment engine `kcdeploy` (modular-server-deployment, design D1–D12), launched by `ops/deploy.sh`. Python 3.11+
standard library only (a test enforces it); lint target py311 (`ruff.toml`). Codes NO architecture: services,
ports, proxies and orchestrators come only from the operator's setup file and modules. Tests:
`uv run pytest ops/deploy`.

| File | Purpose |
|---|---|
| `kcdeploy/__init__.py` | Package marker. |
| `kcdeploy/__main__.py` | `python -m kcdeploy` → `cli.main`. |
| `kcdeploy/cli.py` | `main(argv)`: `COMMANDS`; `usage()` exit 2 (command list, `<setup.toml>`, examples index); `DeployError` → exit 1; `check` (warnings + every `preflight` hook, output masked), `plan` (`print_plan`: order, masked slots, published; runs no hook), `down`, `status` (exit 1 if unhealthy), `backup`.; 5.5: `up`/`upgrade` verify after health via `_verify_or_stop_edge` (failure → `down` of every `route-contract` provider, exit 1), `verify` checks only; `OPTIONS` (`upgrade --no-backup`; no skip-verify option), unknown option → usage 2. |
| `kcdeploy/errors.py` | `DeployError`: operator-fixable problem; message names file, module, slot or setting. |
| `kcdeploy/hooks.py` | `run(plan, resolved, hook, args, capture, timeout, extra)`: argv, no shell, cwd = module dir; env = caller + settings + module `env` + `KC_DEPLOY_*`; missing hook = no-op success; `has()`, `environment()`. |
| `kcdeploy/lifecycle.py` | Group 4 (design D9): `status_of` (JSON `{healthy, detail}`), `logs_since`, `status`, `preflight` (published ports free unless the module's status is healthy; then hooks), `start`, `wait_healthy`, `up(plan, verify)`, `down(plan, only)`, `backup`, `verify_signatures` (cosign `signed_images`; `KEYCONNECT_COSIGN`, PATH, else container), `upgrade(..., allow_no_backup)`.; port-taken hint re-renders raw `publishes` (6.2); Signatures: `verify_signatures` runs in `up` (first install too) and once in `upgrade` before the backup; skipped for a loaded offline set; images under `KEYCONNECT_LOCAL_IMAGES/` skip cosign but must be present (`_image_present`), the rest are verified; a failing local-looking name hints the setting. |
| `kcdeploy/manifest.py` | `load(dir) -> Module` (`Setting`, hooks resolved inside the module, executable); schema errors name dir + field. |
| `kcdeploy/resolve.py` | `plan(setup.toml) -> Plan`: setup schema, settings layering (module defaults < `[settings]` < env file < process env), deprecated-variable mapping with warnings, consistency (`/0` trust, TLS off + https edge), templates `${NAME}` / `${slot:x}` / `$$`, slot providers (one each), topological start order, `Plan.mask()`.; `${late:slot}` reads a slot without an order edge (all provides rendered before env); empty rendered `publishes` dropped (6.2); Derived: `KEYCONNECT_IMAGE_TAG` (empty = version: the tag checked is the tag run), `KEYCONNECT_INSTALLERS_IMAGE` (empty for `KEYCONNECT_INSTALLERS=none`); `KEYCONNECT_LOCAL_IMAGES` must be one local name (`is_local_name`: no `.`/`:`/`/`, not localhost) and adds a plan warning; empty `signed_images` entries are dropped.; a set-but-empty process variable overrides too (`KEYCONNECT_EDGE_BIND_HTTP=` = not published). |
| `kcdeploy/schema.py` | `validate(value, schema)`: type, required, properties, patternProperties, additionalProperties false, items, enum, pattern. |
| `kcdeploy/verify/__init__.py` | `verify(plan, stop_edge_on_failure)`: edge route contract vs `KEYCONNECT_PUBLIC_URL`; `target(plan)` (admin hosts default `gateway.`/`kcadmin.` + host, `KEYCONNECT_VERIFY_CONNECT`/`_CA`, body caps via `size()`), `run(ctx, report)` → `Result(rule, failures)`, `edge_logs` from `route-contract` modules' `logs` hooks. See change: modular-server-deployment. |
| `kcdeploy/verify/checks.py` | `CHECKS`: one named check per contract rule (inference-allowlist, management-paths, internal-paths, admin-gate, path-cleaning, body-caps, client-ip, log-redaction, exposed-ports); `Ctx(target, logs, gate_down, canary)`; `gate_down()` returns restore, called in `finally`; log-redaction needs probe requests in the logs, reports the leak excerpt (`_around`). See change: modular-server-deployment. |
| `kcdeploy/verify/fingerprint.py` | Upstream fingerprints: LiteLLM 401 shape, keyconnect-api envelope/`x-keyconnect-origin`, Keycloak, edge 404; mismatch = unknown. See change: modular-server-deployment. |
| `kcdeploy/verify/probe.py` | Raw HTTP probes (stdlib): request target byte for byte, SNI, `connect` override (like curl --resolve), CA file, chunked / declared-length bodies; `Target`, `Response`, `request()`. See change: modular-server-deployment. |
| `module.schema.json` | Module manifest schema (module incl. `signed_images`, settings, provides, env, hooks). |
| `ruff.toml` | Extends the workspace config with `target-version = "py311"`. |
| `tests/conftest.py` | `make_module`, `make_setup`, `recording` (hooks that log `<module> <hook> <argv>`). |
| `tests/deploytest.py` | `module_toml(name, provides, requires, extra)` helper (on the pytest pythonpath). |
| `tests/fake_edge.py` | L1 fake edge (`Edge(host, broken)`): correct by default; breaks forward-management, log-query, skip-gate, open-internal, no-dot-check, no-cap, fail-open; `api_down` simulates auth service stopped.; `log_file` mirrors the log for a module `logs` hook. |
| `tests/test_cli_check_plan.py` | 3.3/3.6: setup argument required, `plan` runs no hook and masks secrets, `check` runs only preflight, failing preflight names module, published ports listed. |

| `tests/test_cli_up_verify.py` | 5.5 L1: `up` verifies + keeps a correct fake edge; failing edge → FAIL line, exit 1, edge `down`; `verify` stops nothing; `upgrade` needs `--no-backup` without backup module; unknown options exit 2. |
| `tests/test_docs.py` | 3.7: the setup + module blocks of docs/deploy.md §12 pass `deploy.sh check` as written. |
| `tests/test_examples.py` | 6.2–6.5: every `docs/deploy/examples/*/setup.toml` plans (copied with `_shared`, symlinks dereferenced, `.env.example` filled); only `CHANGE-ME` secrets; shared modules load, hooks executable; late refs present. |
| `tests/test_examples_lib.py` | 6.2: `derive.py` (https, http+port, internal CA + custom admin hosts, TLS off, bad URL) and `status.py`. |
| `tests/test_launcher.py` | 3.1: no args / unknown command list the commands; old python → install hint; engine imports only stdlib. |
| `tests/test_lifecycle.py` | Group 4: argv literal + cwd + secrets only in env, status JSON, logs since, up order/health/verify, preflight stop + mask, port taken vs own port, up failure, health timeout, down reverse, backup, upgrade (cosign → backup → up; unsigned / failed backup change nothing; `--no-backup`).; Local builds: only the prefix skips, refused without the setting (hint), registry-like prefixes refused, missing local image refused before any up, plan warning, tag checked = tag run, switched-off image not checked. |
| `tests/test_manifest.py` | 3.2: valid manifest loads; invalid ones (missing provides, unknown key, bad names/types, hook missing/outside/not executable, TOML error) name dir + field. |
| `tests/test_resolve.py` | 3.3–3.5: setup loading, slot order/errors/cycles, settings layering, required, conflicting defaults, `/0` refused, TLS off + https, deprecated mapping.; late refs (no cycle, unfilled fails), empty publish dropped (6.2); Installers image derived / off for `none`. |
| `tests/test_verify_checks.py` | 5.1/5.3 L1: raw target unchanged, correct edge passes every rule, each break reported as its rule, gate-down restores the auth service, fail-open reported, logs without probes fail, long-line leak excerpt, size units. |

| `tests/test_verify_fingerprint.py` | 5.2 L1: each fingerprint on recorded responses; mismatching body = unknown. |
