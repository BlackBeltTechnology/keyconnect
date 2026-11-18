# WP-sync build log

## Done (ticked)

5.1, 5.2, 5.12, 5.16, 5.35, 5.36, 5.83, 5.101.

## Implemented, tasks not ticked yet (behaviour exists, L2 test still to write)

- **5.3** membership store + sync + event handling: `identity/` (store, keycloak client, sync, mirror,
  tenancy, service, signature, rules, groups), route `/internal/keycloak-events`. L1 halves of 5.19,
  5.22-5.24, 5.30, 5.94, 5.95, 5.97, 5.47, 5.100 pass in `server/api/tests/unit/sync/`; L2 versions remain.
- **5.4** reconcile (keys and teams) + `audit.record`: `litellm_admin/reconcile.py`, `audit.py`. Deployment
  reconcile (admin disable/delete detection of accounts, 20 % rule, `kc_*` restore, cache/guardrail/fallback
  checks, model group guard 5.90/5.91) is NOT done; it needs WP-accounts' desired-state per account.
- Admin seats `litellm_admin/seats.py` (L1 halves of 5.32, 5.33, 5.74, 5.75 pass).

## Next, in order

1. `routes/web/keys.py` (`/api/web/access`, list/create/revoke) on `litellm_admin.keys` — needs WP-websec's
   `web_principal`/`web_csrf`; test with `app.dependency_overrides`. After create/revoke call
   `service.get().reconcile()` (spec: reconcile right after each change). Rate limit 10/h is WP-websec's.
   Remove the routes from `OPEN`-exclusion in `server/api/tests/unit/test_routes.py` (add to `OPEN`) and
   regenerate `server/api/openapi.json`.
2. L2 tests in `tests/integration/test_sync_*.py` for the ticked-L1 behaviours: 5.19, 5.22-5.24, 5.30-5.33,
   5.41-5.47, 5.74, 5.75, 5.92-5.99. Keys can be created in L2 through the web route once WP-websec's
   sessions exist, or via `compose exec keyconnect-api /venv/bin/python -c ...` calling `litellm_admin.keys.create`.
   `full_sync()` helper in `test_sync_events.py` shows the exec pattern; the backstop has no HTTP trigger.
3. Deployment reconcile with WP-accounts (5.76-5.81, 5.62, 5.84): agree on who writes `kc_status`.
4. Sharing-rule clamp (5.14, 5.86 belong to WP-sharing) consumes `group_sharing_rules` + `kc:group:*:rules`.
5. Realm defaults from `KEYCONNECT_CONFIG_FILE` (`identity.rules.DEFAULTS` is a constant now; YAML needs a
   pyyaml dependency).
6. Remaining tests: 3.29, 3.31-3.35, 3.85-3.87, 5.6-5.11 (some are WP-websec's per architecture.md), 5.17-5.29,
   5.34, 5.37-5.40, 5.48-5.57, 5.58-5.67 (L3, need web), 5.68-5.73 (websec extras), 5.85, 5.87-5.89 (route
   table enumerations, easy L1).

## Decisions taken

- `keyconnect-admin` composite = realm-management `manage-users`, `view-users`, `query-groups`, `query-users`.
  Keycloak has no `manage-groups` role (spec name); group management is covered by `manage-users`.
- `kc-sync` gets the `kc-admin-api` client scope: Keycloak 26.8.2 enforces an audience check on the admin
  REST API (keycloak#54885); without it every admin call is 401.
- The step-up / LoA flow for `kc-gate` (acr 2, `max_age`) is not in the realm export yet (gate = WP-websec;
  add `acr.loa.map` + a conditional OTP/WebAuthn browser flow when the gate is built).
- Redirect URIs use `KC_REALM_SCHEME`, `KC_REALM_HOST`, `KC_REALM_PUBLIC_URL` placeholders set in compose
  (dev: `http://<domain>:<port>`); production compose must set `https` and the bare domain.
- Sharing rules: any invalid field rejects the whole `keyconnect.sharing` value (last valid rules stay);
  the per-field scenarios in the test plan pass under this reading.
- Group state: a subgroup membership counts every ancestor (path prefixes), so `/platform/infra` alone is "many".
- Key value collision: `/key/info` before generate, team verified after (spike 2.12). The `/key/update`
  failure fallback (3.87 re-issue with the same secret) is impossible because only the hash is stored; on a
  move failure the error propagates and the next sync retries. Spike 2.12 passed, so the fallback is moot.
- Disabled user: keys are revoked (deleted), not blocked (spec "revoke them on disable").
- Admin grant time = when KeyConnect first saw the role (Keycloak has no grant timestamp).
- Seats: only LiteLLM users that are KeyConnect users are deleted; unknown LiteLLM users are left (logged).
- Mirror writes use MULTI/EXEC pipelines + `INCR kc:mirror:version`, not the `kc_mirror_apply` Lua op
  (WP-gateway may switch the writer to the op later; key shapes follow `ledger/keys.py`).
- `services.py` (approved shared hook) starts the identity service from the app lifespan: rehydrate the
  mirror (sets `kc:mirror:ready`), then `run_forever` (full sync + reconcile every 300 s, retry 30 s).
- Operator alerts are inserted as `operator_alerts` rows (one open per incident); sending is WP-websec's.
- `ops/dev-env.sh` tops up missing keys in an existing `ops/.env` (approved); 5 new secrets.
- The WP-theme reserved `COPY` line went into my Dockerfile commit 1bb3239 (it was in the working tree).

## Mocks / soft dependencies to replace

- `identity/tenancy.py` calls `sharing.end_ties` and `sharing.notify.emit` by import at call time and skips
  them (log line) while WP-sharing has not landed. Own accounts are paused/resumed/moved on the `accounts`
  row only (`paused_by="keyconnect"`); WP-accounts must propagate to the deployment `kc_status` and the
  `kc:account` mirror.
- `auth.py` (WP-websec) should call `identity.store.resolve(user_id)`; on None call
  `identity.service.get().user(user_id)` and resolve again.

## Known failures / notes

- None in WP-sync tests. `uv run ruff check` reports errors in WP-gateway's in-flight `server/plugin/routing.py`
  and `ruff format --check` lists other WPs' files; mypy reports `server/plugin/state.py` (WP-gateway).
- Slot 2 must be recreated with `ops/test-stack.sh 2 down -v` after realm export changes (import keeps an
  existing realm).
- Test counts at handoff: `server/api/tests/unit/sync` 62 L1, `tests/integration/test_sync_*` 14 L2.
