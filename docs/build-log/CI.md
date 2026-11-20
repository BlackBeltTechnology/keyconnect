# CI build log

## 2026-11-20: GitHub CI green on fix/ci (before pushing develop)

Branch `fix/ci` = local develop (today's merges + archived change) + `origin/fix/release-ci` (release bundle work,
CI fixes). Runs: `ci.yml` by workflow_dispatch on `fix/ci`; no local containers.

Merge: conflicts in `docs/deploy.md` (Claude Code compat section kept, "3. Upgrade" from the release bundle with the
realm-sync paragraph), `ops/AGENTS.md`, `api_client.rs` and `test_sync_realm.py` (develop's side). The temporary
`ci-debug.yml` / `.github/ci-debug-files` were removed (unpinned action failed the release job).

Product bugs found by the stack tests:
- **Sharing mirror race** (X216, `test_yes_racing_disconnect_never_leaves_a_live_gift`): a Yes's after-commit
  mirror write read the gift live, a disconnect then ended it and mirrored DEL first, and the late write brought
  `kc:gift:*` back. `sharing/mirror.py`: mirror read + write run under one Postgres advisory transaction lock
  (`sync()`, also `everything()`), across api replicas. L1 `test_mirror_writes_never_reorder_with_a_later_commit`.
- **Replica readiness before LiteLLM listens**: the plugin's `:4001/ready` came up inside LiteLLM's startup, before
  uvicorn bound :4000, so `up --wait` / Caddy saw a healthy replica that reset connections (`Connection reset by
  peer` after every LiteLLM restart in L2). `readiness.serve(app_port=4000)`: 503 until the port accepts.
- **Passkey offer on a silent sign-in**: the web callback offered a passkey whenever `auth_time` was < 60 s old, so a
  web sign-in right after the gate's sign-in (same Keycloak session) got the offer plus a second-factor step-up
  (spec: no offer on a silent sign-in). Now also `auth_time >= ` the login's start (`wall` in the login record).
- **axe `scrollable-region-focusable`**: the long install command in `.copyable code` scrolls; `tabindex="0"`.

Tests adapted to intended behaviour / CI environment:
- realm-sync is the 12th compose service (`test_release_compose`).
- `deepseek_at_fake`: definitions take https URLs only, models list at the https fake OAuth (needs `fo`, also
  imported by `test_desktop_sharing`).
- `test_sync_tenancy`: `quota._unknown` is gone, uses `quota._pollable`.
- `websec_seats.py` (run by L3) adds `tests/support` to `sys.path` (kc_test_containers).
- slow ledger X231 waits one copy refresh (30 s) after writing Priya; map reload X116: replica 2 may already be on
  the new map when retried (LiteLLM replicas share cost-map reloads through their database).
- `test_websec_litellm_sso`: the api replicas' own LiteLLM calls (seat sync `/user/new`, api-b) are not "reached
  through the proxy" (matched by address in LiteLLM's JSON access log).
- guard X149 waits for both LiteLLM replicas before and after the reconcile.
- unknown price E272: the served map lists only served models, so the priciest Anthropic entry is read from it
  (no fixed $15/$75 Opus).
- desktop `Keycloak` helper uses `admin_client` (token renewed on 401); min-app-version user is put in a group.
- F104/F105 (L3): silent web sign-in after the gate, no passkey offer to skip; F104 waits 2 s first (Keycloak's
  `auth_time` has whole seconds, so a gate sign-in under a second before the web login looks fresh).
- `test_sync_web` E302: the store override is written right before the reads, api-b paused (a backstop sync
  between them restored Keycloak's admin role).
- L2 runs with `faulthandler_timeout=900` and `test_sync_keys` subprocess timeouts: one run hung 65 min in
  `test_sync_keys` (not reproduced; the next runs passed).
- Keycloak image: the SPI's Maven `go-offline` is retried (Maven Central answered "could not find artifact" for
  maven-dependency-plugin 3.8.1 once, failing one shard's build).
- slow-delete disk guard 20 GB (10x the 2 GB table bound; a runner has about 35 GB).
- Parent decision: wall-clock budgets (P111 model-list p95, P110 added latency) are opt-in `KC_PERF=1` on a quiet
  host before a release; shared runners skip them (noted in the test plan's Performance section).
