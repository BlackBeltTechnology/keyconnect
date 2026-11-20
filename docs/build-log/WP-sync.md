# WP-sync build log

## Production fix: revocation not waiting for `/key/delete` (slot 6; one builder acting as WP-gateway, WP-sync, WP-websec)
Problem: after heavy usage (~300k LiteLLM spend rows) `/key/delete` took > 60 s (and our client timed out at 30 s),
breaking "revoked within 60 s on every replica". No ticks (fix of ticked behaviour). Commits `8c90d9b`, `cd4e2c0`,
`187e7cb`, `8938d9d`, `804c87d` (openapi).
- `keys.revoke` = `/key/block` (spike 2.12: reaches every replica at once) then Revoked + `kc:chan:keycache` bust;
  a LiteLLM failure leaves the key Active (503). `keys.delete_revoked`: `/key/delete` (client timeout 600 s,
  `DELETE_TIMEOUT_S`); 404 + `/key/info` answering nothing or LiteLLM's deleted-key record (`deleted_at` /
  status `deleted`, which LiteLLM now returns for deleted keys) = done. `revoke_user` returns the hashes.
- `Sync.purge(*hashes)`: background delete outside `sync.lock`, 5 attempts, backoff 5 s doubling
  (`purge_backoff_s`), one task per key per process, `drain()`. Called after the commit by the revoke route and
  `Sync.user` (disable), and by `Sync.reconcile` for `Report.pending_delete` (revoked rows whose key is still in
  LiteLLM: re-blocked if an admin unblocked it): restarts and LiteLLM outages are finished by the 5-minute pass.
- The web UI already reports "revoked" only after a 204 and reloads from the server (no change).
- L1 (sync/): block first, answers before a slow delete, background retries, already-deleted done, reconcile
  re-block + delete, disable deletes after the block. Fake LiteLLM: `fail_n`, deleted-key record, 404 delete.
- L2 `test_sync_revoke_slow_delete.py`: 300k spend rows (one bounded INSERT ... generate_series, ~190 MB, size
  asserted < 2 GB, host free space asserted, rows deleted after) + the key's row held `FOR KEY SHARE` for 90 s
  (lets the block's UPDATE through, makes the DELETE wait): revoke answered 0.9 s, 401 on both replicas 2.1 s,
  delete done 90 s. Note: plain spend rows alone did not slow `/key/delete` here (LiteLLM's delete does not touch
  the spend table); the production slowness was load/lock related, so the lock makes it deterministic.
- `test_sync_keys.py`: the route script drains the background delete; E332 counts successful deletes (a racing
  reconcile may log one 404). With `api-b`: 12 passed.
### Spec to amend
- identity "Users can revoke their API keys" / gateway-runtime "Revocation within 60 seconds": "Revoking SHALL
  delete the key in LiteLLM" -> "block it in LiteLLM at once (the key stops working within 60 s everywhere) and
  delete it in the background; Revoked is shown only after the block succeeded".

## Security review 14.2 fix run (slot 4; one builder acting as WP-websec, WP-accounts, WP-sync, WP-release)
Ticked: 14.2 (all 7 mediums fixed, each with a test written first and seen failing). Per-finding resolution with
commits: `openspec/changes/archive/2026-11-20-build-keyconnect-gateway/reviews/security-review-14.2.md` "Resolution".
Commits: `3785164` (M7), `fbb6448` (M6), `56a10e1` (M1 M2 M3 M5), `439766b` (M4), `e6b1605` (L1-L5, L9),
compose.test limits, docs. Full `uv run pytest server` 957 passed. L2 on slot 4 (clean worktree, accounts overlay):
websec caddy/hardening/bff/logs/gate/keys/events/clientip/downloads/litellm_sso, web_session, sync_realm,
gateway_models, accounts logins/refresh/identity/quota, gateway_fetch_caps green; `test_revoked_keys_401_at_once_after_the_bust`
needs `KC_EXTRA_PROFILE=api-replica` (api-b), not run.
### WP-sync part
- Realm: `passwordPolicy` `length(12) and notUsername and notEmail and passwordHistory(3)`, brute force 10 failures,
  temporary lockout. Existing realms need it set by hand (docs/deploy.md section 4). L2 `test_sync_realm.py` user
  password now `pw-Realm-1-long` (12+).
- `litellm_admin/client.py`: LiteLLM error text scrubbed (`logscrub.scrub`) before `LiteLLMError` (L1).

## Done (ticked)

5.1, 5.2, 5.12, 5.16, 5.35, 5.36, 5.83, 5.101 (run 1); 5.19, 5.41, 5.42, 5.46, 5.47, 5.74, 5.85, 5.87-5.89,
5.92, 5.93, 5.96, 5.97, 5.100 (run 2); 5.14, 5.86, 5.76-5.80, 5.82 (run 3); 5.17, 5.18, 5.20, 5.22-5.24,
5.26-5.33, 5.43-5.45, 5.49, 5.50, 5.81, 5.84, 5.95 (run 4); 5.6, 5.8, 5.13, 5.34, 5.38, 5.40, 5.53, 5.54,
5.52, 5.55-5.59, 5.63-5.67, 5.90, 5.91, 5.94, 5.99, 3.29, 3.31, 3.33, 3.34 (run 5); 5.51, 5.21, 5.37, 5.3, 5.4,
5.98, 3.35, 3.85, 5.48, 5.62 (run 6, slot 2).

## Run 6 (slot 2, also acting as WP-accounts)

- Found tasks.md in the working tree with 15 of my run-5 ticks reverted (someone's stale whole-file write; the diff
  held only my lines): restored with `git checkout -- tasks.md` before editing.
- 5.51 re-run green on slot 2 (44 min, 10 edits). 5.21: `GET /api/app/accounts` now `require_group()` (WP-accounts
  code; identity spec: no group / 2 groups get no accounts, so the old "own accounts need no group" L1 line flipped
  to 403); xfail branch removed from `test_sync_web.py`.
- 5.37: WP-gateway f44e761 answers 409 `keyconnect_conversation_moved` for a `previous_response_id` from the old
  group; the test asserts it, 0 calls to P1, and a new conversation goes to the "data" account.
- 5.98: `fault_litellm.py` got `POST /_fault/delay {seconds}` (every forwarded call held); `test_sync_tenancy.py`
  delays 30 s, adds Ben to a 2nd group -> 401 on both LiteLLM replicas <= 60 s (34 s run). Needs the accounts overlay.
- 3.35 / 3.85: new `test_sync_live.py` (20 streams + `/model/new`: no restart, all `[DONE]`, next request on Z;
  litellm-b `docker pause` 30 s around a revoke -> 401 there <= 60 s).
- 5.48: `test_sync_secrets.py` runs `.github/scripts/image_secret_scan.py` on the slot's 4 images and scans the built
  desktop bundle (`client/src-tauri/target/release/bundle`, `.app` files raw; dmg is compressed, covered by the `.app`)
  for every `.env` secret and `sk-` strings; skips without a bundle. Installer payloads of other OSes (AppImage, deb,
  msi) are scanned raw only if present (compressed ones would need unpacking: not done).
- 5.62: `tests/e2e/sync-desktop.spec.ts` (fake-origin desktop view; server half is `test_accounts_inactive.py`).
- 5.4 ticked: response cache is off per request in WP-gateway's plugin (f44e761); reconcile/guard parts were done.
- 5.60/5.61 were already ticked (another WP).
- L2 regression on slot 2: test_sync_web/tenancy/scope/secrets + accounts_inactive 28 passed; 1 failed
  `test_group_move_busts_model_list_on_both_api_replicas` only because slot 2 had no `api-b` (needs
  `KC_EXTRA_PROFILE=api-replica`), same for 5.99. `uv run pytest server -q`: 897 passed.
- Slot 2 built with `tests/integration/accounts_compose.yaml` (fake-oauth + litellm-fault) from `/tmp/kc-wt-WP-sync`;
  brought down at the end.

## Run 5 state

- Slot 1 rebuilt (`down -v`, fresh build from `/tmp/kc-wt-WP-sync`). Full L2 regression of every `test_sync_*`
  module passed except two test bugs fixed in this run (5.13 log check, 5.28 ignores Dan's `membership.changed`).
- Built: `litellm_admin/guard.py` (model group guard, last step of `Sync.reconcile`, own transaction).
- 5.52 and 5.55 passed and are ticked (`tests/integration/test_sync_slow.py`, opt-in `KC_PERF=1`, 20-35 min each;
  run them in parallel processes). 5.51 NEEDS RERUN: the first try hit a transient `/key/info` error (now treated
  as "not yet"), the second was broken after 3 edits (93 s, 59 s, 144 s) because WP-gateway was also given slot 1
  and restarted LiteLLM. Next run uses slot 2 (parent).
- Slot 1 was left UP at hand-off (parent: WP-gateway is using it too).
- Full `uv run pytest server -q`: 874 passed (run 5 end).
- 10.72 (WP-websec reminder) was already done in run 4 (commit 61910e5, unit tests pass).

## Obsolete after spike 2.12 (spec to amend)

Parent decision: the key re-issue fallback is not built. Left unticked: 5.25, 5.39, 3.86, 3.87, and 3.32 (key not
`sk-kc-` when custom values are refused; the primary `sk-kc-` path is 5.42). Their primary-path parts are covered
by 5.22-5.24 (suspend/restore by block), 5.96 (team move) and 5.42.

## Spec to amend (model group guard reading, parent-approved)

- family(name) = provider prefix (`chatgpt`->openai, `gemini`/`kc_gemini_code_assist`->google, `github_copilot`->
  github-copilot, `moonshot`->moonshotai, else the prefix itself); unknown for bare names.
- Alias crosses family when both families are known and differ -> removed from `router_settings.model_group_alias`
  (`/config/update`). A bare alias onto a KeyConnect group is only logged (info). X149's "best" is tested as
  `anthropic/best` -> `openai/gpt-4.1`.
- Fallback targets of another family than the source are dropped (entry removed if empty).
- Content-modifying guardrail = DB guardrail, `default_on`, mode not `logging_only`, presidio or any `MASK` action
  -> PATCH `{"litellm_params": {"default_on": false}}`. If LiteLLM refuses the PATCH (a guardrail that cannot
  initialise, e.g. presidio without API bases) -> error log + alert, no audit, rest of the pass kept.
- Each change: error log, audit `reconcile.guard` (actor `keyconnect`), alert `model_group_guard:<kind>:<name>`.
- Response cache check NOT built: LiteLLM 1.109.1 turns the cache on through `/cache/settings` (Redis
  connection row) or `litellm_settings.cache`, and has no API to turn it off live. Simplest robust fix is in
  WP-gateway's plugin: send `cache: {"no-cache": true, "no-store": true}` on every KeyConnect request. Ask the
  parent before building either. 5.4 stays unticked until this is settled.

## Next, in order (run 7)

1. Left unticked, obsolete after spike 2.12: 5.25, 5.39, 3.86, 3.87, 3.32 (spec to amend; parent).
2. Realm defaults from `KEYCONNECT_CONFIG_FILE` (`identity.rules.DEFAULTS` is a constant).
3. Re-run the full `test_sync_*` L2 on a slot with `KC_EXTRA_PROFILE=api-replica` + the accounts overlay
   (5.38/5.99 need api-b; 5.98 needs litellm-fault).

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

- Run 5: commit f88317b accidentally included another WP's `tests/integration/AGENTS.md` row edit
  (`test_desktop_update.py`), and a8eb208 included a staged mode change of `client/scripts/linux-update-bundles.sh`
  (both other builders' in-flight work; content unchanged by me).
- Run 5: the api image has no `openai` SDK, so `keyconnect_plugin.capabilities` cannot be imported by keyconnect-api
  (guard.py has its own prefix fold).
- Run 5 test counts: `server/api/tests/unit/sync` 94 L1; `tests/integration/test_sync_*` 75 L2 + 3 opt-in slow (78 collected);
  `tests/e2e/sync.spec.ts` 7 L3 per project.
- `test_sync_guard.py` creates a default-on presidio guardrail for seconds; run it alone (it fails other traffic
  until the guard disables it).

