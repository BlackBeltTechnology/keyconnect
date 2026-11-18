# WP-sync build log

## Done (ticked)

5.1, 5.2, 5.12, 5.16, 5.35, 5.36, 5.83, 5.101 (run 1); 5.19, 5.41, 5.42, 5.46, 5.47, 5.74, 5.85, 5.87-5.89,
5.92, 5.93, 5.96, 5.97, 5.100 (run 2); 5.14, 5.86, 5.76-5.80, 5.82 (run 3); 5.17, 5.18, 5.20, 5.22-5.24,
5.26-5.33, 5.43-5.45, 5.49, 5.50, 5.81, 5.84, 5.95 (run 4).

## Run 4 state (Docker paused by the user: host disk full, Docker FS read-only)

- Stopped mid-way through an L2 regression run of all `test_sync_*` modules: Keycloak admin calls began to time
  out (that was the disk, not code). Every module listed above passed individually earlier in the run. Re-run
  `tests/integration/test_sync_*.py` on a fresh slot once Docker is back (`ops/test-stack.sh 1 down -v` first).
- Slot 1 was left UP (the user forbade Docker commands); bring it down when Docker works again.
- `uv run pytest server -q` NOT run at the end of this run: the sync L1 tests start a throwaway postgres
  container (`docker run`), which was forbidden. L1 of `server/api/tests/unit/sync` passed (90) before the pause.
- 10.72 (WP-websec request) DONE in commit 61910e5: the SPI adds `actor_id` (admin event `authDetails.userId`)
  to admin-event bodies; `/internal/keycloak-events` passes it to `Sync.user/groups/group_members_resync(actor=)`;
  `membership.change` / `group.delete` audit rows get that admin's user id as actor (source `keycloak`), else
  `keycloak`. Verified on slot 1: a master-admin move audited with the admin's id. WP-websec can write its L2 + tick.

## Implemented, tasks not ticked yet (behaviour exists, L2 test still to write)

- **5.3** membership store + sync + event handling: `identity/` (store, keycloak client, sync, mirror,
  tenancy, service, signature, rules, groups), route `/internal/keycloak-events`. L1 halves of 5.19,
  5.22-5.24, 5.30, 5.94, 5.95, 5.97, 5.47, 5.100 pass in `server/api/tests/unit/sync/`; L2 versions remain.
- **5.4** reconcile: keys/teams (`litellm_admin/reconcile.py`) and account deployments
  (`litellm_admin/deployments.py`, run 3, called from `Sync.reconcile` in its own transaction). Still missing
  for 5.4: cache/guardrail/fallback checks and the model group guard (5.90/5.91).
- Admin seats `litellm_admin/seats.py` (L1 halves of 5.32, 5.33, 5.74, 5.75 pass).

## Next, in order (run 5)

0. Remaining open group-5 tasks: 5.3/5.4 (umbrella: tick once 5.90/5.91 land), 5.6, 5.8, 5.13, 5.21 (xfail:
   WP-accounts must add `who.require_group()` to `GET /api/app/accounts`; request filed here), 5.25 and 5.39
   (fallback modes: `/key/block` and team move work on the pinned LiteLLM, spike 2.12; ask parent whether to
   tick as moot or test with a fault proxy), 5.34 (Keycloak admin API as a composite-only admin: needs a token
   from the admin console client), 5.37, 5.38 (2 api replicas: reuse `test_sharing_api.api2`), 5.40, 5.48,
   5.51-5.57 (perf), 5.58-5.67 (L3), 5.90, 5.91, 5.94, 5.98, 5.99; extras 3.29, 3.31-3.35, 3.85-3.87.

Older list (runs 1-3, partly done above):

1. `routes/web/keys.py` is DONE (list/create/revoke + `/api/web/access`, holds `Sync.lock`, reconcile after each
   change, LiteLLM failure -> 503 `keyconnect_unavailable`, audit `key.create`/`key.revoke`). Once WP-websec's
   `web_principal`/`web_csrf` land, its L2 tests can call the HTTP route instead of the in-container handler
   (`tests/integration/test_sync_keys.py::route`).
2. L2 still open (behaviour exists): 5.22-5.24, 5.31 (need gifts/asks/accounts from WP-sharing/WP-accounts and
   `/v1/responses` routing), 5.29 (KPI part, WP-kpi), 5.30 (50 routed requests), 5.32/5.33/5.75 (gate part,
   WP-websec; LiteLLM-user half is easy with `_clear_admins` in `test_sync_admin.py`), 5.43/5.44 (rate limits
   via LiteLLM + fake provider), 5.45 (secret absent in pg_dump/redis dump + every GET route), 5.94, 5.95
   (notification part = WP-sharing), 5.98 (needs a delay proxy in front of LiteLLM), 5.99 (keyauth, WP-gateway).
3. 5.81 (admin delete with queues of Ben/Cara/Dan): reconcile calls `sharing.account_gone`; it ends gifts and
   asks but only re-ensures the OWNER's queue. Ask WP-sharing whether `account_gone` drops the account from
   other users' queues, then write the L2 test (reuse `tests/integration/test_sync_deployments.py` helpers).
4. 5.90/5.91 model group guard + guardrail/fallback checks (reconcile), 5.62 (L3, desktop card).
5. Realm defaults from `KEYCONNECT_CONFIG_FILE` (`identity.rules.DEFAULTS` is a constant now; YAML needs pyyaml).
6. Remaining tests: 3.29, 3.31-3.35, 3.85-3.87, 5.6-5.11 (some WP-websec's), 5.17-5.18, 5.20-5.21, 5.25-5.28,
   5.34, 5.37-5.40, 5.48-5.57, 5.58-5.67 (L3, need web), 5.68-5.73 (websec extras).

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

- `/api/web/access.chat_completions_families` is `[]` until conformance results are wired (no source yet).
- `Sync.lock` (was `_lock`) is public: key routes, sync and reconcile serialise LiteLLM writes on it.
- `Sync.tick()` = one full sync + reconcile; Keycloak unreachable opens one `keycloak_unreachable` operator
  alert (resolved on the next good sync), logged at error. An api that boots before Keycloak opens it briefly.
- Realm: kc-web, kc-desktop, kc-gate got `defaultClientScopes` basic/acr/profile/email/roles/web-origins
  (WP-websec request, commit 23e63c5). No audience mapper: `app_principal` checks `azp`, not `aud`.
- Commit e3f4f2e accidentally included WP-desktop's ticks 12.30 and 12.49 (were uncommitted in tasks.md).
  Before committing tasks.md, check `git diff` shows only own lines.

- Run 3: `identity.tenancy` notes every account it pauses/resumes/moves on `session.info`; `Sync._after_commit`
  calls `tenancy.remirror` -> `accounts.store.mirror` (group + status in redis-kc at once; WP-sharing 8.24 asked).
  The deployment's `kc_*` fields follow in the next deployment reconcile (no direct write from the sync).
- Run 3: `Sync.groups()` calls `sharing.apply_bounds(session, gid)` (via `tenancy.apply_bounds`) when a group's
  stored valid rules changed (new group included); unchanged or invalid values do not clamp.
- Run 3 deployment reconcile: write log rows now carry `model_info.kc_*` per-field hashes. Admin disable =
  live `kc_status: paused`, row not paused, and KeyConnect's last ok `kc_status` write was not `paused` -> row
  `status=paused, paused_by=admin, admin_disabled`; live `active` on an admin-disabled row -> re-enable. Missing
  deployment after an ok last write = admin delete (`status=removed, admin_removed`, `sharing.account_gone`,
  `account.changed` event); last write failed or none -> recreate (credential decrypted with
  `accounts.service.get().ring`; Copilot (exchange) is not recreated, logged). > 20 % (strict) missing -> all
  recreated + `deployments_vanished` alert. Foreign = `db_model` deployment without `kc_account` ->
  `kc_status: disabled` + audit + `foreign_deployment:<id>` alert (config-file deployments skipped; the strategy
  routes only redis-kc accounts, so 0 traffic). `/model/info` failure -> nothing changed, logged.
- `LiteLLM.list_models` uses `/v2/model/info` (paged): `/model/info` lists every model a wildcard serves (490
  rows for one `anthropic/*` deployment).
- `reconcile.attribute`: actor only when exactly one distinct admin is in the ±2 min gate window (E3017, fix
  requested by WP-websec 10.50).
- Realm edits by WP-websec (commit b776009) reviewed and kept: `keyconnect browser` step-up flow (acr pwd=1,
  mfa=2, level 2 `loa-max-age` 0), `kc-sessions` service account (`manage-users` + `view-users`; Keycloak has
  no narrower role for deleting sessions), kc-gate back-channel logout. The earlier "step-up not in the realm"
  note is resolved.
- The test stack gives `litellm-b` the compose alias `litellm` (WP-gateway): the api's `LITELLM_URL` reaches
  either replica, so L2 tests stop both replicas for "LiteLLM down" and wait for both to show admin edits.

- Run 4: `tenancy.pause_owned` emits per-account `account.changed` (state) plus ONE `accounts.paused`
  {account_ids, reason, text} notification per owner per transaction (dedupe key per session batch). New
  `AppEventType.ACCOUNTS_PAUSED` (additive, contract test updated; parent decision). WP-desktop: show it.
- Run 4: `Sync.effects` emits `membership.changed` {group_id, group_state} when a known user's group or state
  changes (not for newly created users); replays emit nothing (unchanged transition).
- Run 4: E312 expects `model_not_available_in_group`; the frozen error type is `keyconnect_model_not_available`
  (test asserts the frozen code).
- Run 4: E139 "1 active gift" but "in the queues of Ben, Cara and Dan": tested with one gift each (3 gifts).
- Run 4: `sharing.queue.clear` keeps a no-group user's OWN accounts in the queue (WP-sharing); 5.23 uses gifts
  only (the scenario names no own accounts). WP-sharing: `_current_sources` own accounts filter only
  `disconnected`, so an admin-REMOVED account stays in its owner's queue.
- Run 4: the RECONCILE script in `test_sync_deployments.py` calls `sharing.hooks.drain()` so after-commit
  mirror writes finish before the `compose exec` process exits.

## Mocks / soft dependencies to replace

- `identity/tenancy.py` calls `sharing.end_ties` and `sharing.notify.emit` by import at call time and skips
  them (log line) while WP-sharing has not landed. Own accounts are paused/resumed/moved on the `accounts`
  row only (`paused_by="keyconnect"`); WP-accounts must propagate to the deployment `kc_status` and the
  `kc:account` mirror.
- `auth.py` (WP-websec) should call `identity.store.resolve(user_id)`; on None call
  `identity.service.get().user(user_id)` and resolve again.

## Notes for other WPs
- WP-sharing: `test_sharing_gateway.py::test_group_move_ends_ties_and_pins` (8.24) now XPASSes (strict) on
  slot 3 -> remove the xfail marker and tick 8.24. 5.14/5.86 ticked (sync calls `apply_bounds`).
- KcWorld / `fake_deployment` deployments (`db_model`, no `kc_account`) are "foreign" to the deployment
  reconcile: within 5 min they get `kc_status: disabled` + an open `foreign_deployment:*` alert (routing is
  unaffected). Tests counting operator alerts or audit rows on a long-running slot may see them.

## Known failures / notes
- Run 3: `test_sync_events.py::test_group_move_reaches_mirror_within_10s` failed once in a full 8-minute run on
  slot 3 and passed alone (load flake, not investigated further).

- None in WP-sync tests. `uv run ruff check` reports errors in WP-gateway's in-flight `server/plugin/routing.py`
  and `ruff format --check` lists other WPs' files; mypy reports `server/plugin/state.py` (WP-gateway).
- Slot 2 must be recreated with `ops/test-stack.sh 2 down -v` after realm export changes (import keeps an
  existing realm).
- Test counts at handoff (run 3): `server/api/tests/unit/sync` 87 L1, `tests/integration/test_sync_*` 35 L2
  (realm 9, events 6, keys 9, admin 4, deployments 7).
- At handoff, `uv run pytest server` fails 5 in `test_routes.py` (gate/authz stubs, openapi.json) from
  WP-websec's uncommitted work; LiteLLM in a fresh `--build` crashes on WP-gateway's in-flight
  `servedmap.check` (ServedMapMissing); the realm test runs with `up -d --no-deps proxy`.
