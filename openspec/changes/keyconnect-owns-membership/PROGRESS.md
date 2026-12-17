# Progress (work/membership)

Working notes so the implementation can be continued; delete at archive.

## Done (ticked in tasks.md)
- 1.1 migration `0006_membership_records.py` (users.status/suspended_at, memberships.kind, roles + group-admin
  trigger, live-name index, `membership_effects_pending`, migrate-log report, down to 0.4.0 shape).
- 1.2 `identity/membership.py` `MembershipService` (+ `set_rules`), `identity/sync.py` reduced to LiteLLM
  convergence/reconcile/pending retry, `identity/store.py` on the records, `mirror.py` same redis shape.
- 1.3 `auth.resolve` reads the records; suspended = 403 `keyconnect_suspended`; no home group = 403 "You need an
  invite to join KeyConnect. Ask a group admin for an invite link." (`errors.NEED_INVITE`).
- 2.1 sign-in upsert (`signed_in`) from the web callback and on first desktop token.
- 2.4 seats from `roles.granted_at`.

Also done but task still open: `KEYCONNECT_FIRST_ADMIN_EMAIL` setting + first-admin grant in `signed_in` (2.2 needs
its own L1 tests and the preflight checks); `/internal/keycloak-events`, `identity/keycloak.py`, `groups.py`,
`signature.py`, kc-sync/events settings removed (3.1 still needs ops/deploy, compose and docs cleanup).

## Current task
2.2 first admin: L1 tests (match, case-insensitive, unverified, active admin exists, all suspended), preflight
warning (unset on fresh install) and refusal (registration on without SMTP).

## Next
2.3 suspension session ending (`service.set_end_sessions` hook: delete web sessions + desktop offline sessions via
kc-sessions; not wired yet), 3.1 rest, 3.2 SPI removal, 3.3 realm export + cleanup step, 3.4 kcadmin host removal,
4.x upgrade test from 0.4.0 on slot 4 + docs/CHANGELOG, 5.x L3 + full L2 on slot 4 (tasks say slot 1: this worktree
may only use slot 4). L2 fixtures (`tests/integration`) still create groups/roles in Keycloak: they need a
KeyConnect seam (plan: a `membership` jobs subcommand run in the api container, or the plugin routes of change 2).
Then change `group-admins-and-admin-plugin`.

## Test state (L1 `uv run pytest server ops/deploy`)
1855 passed, 2 skipped; known failing, not caused by this change (fail on the base commit too):
- `ops/deploy/tests/test_examples.py::test_index_links_every_example_and_the_spec_lists_them` (all-external example
  missing from the examples index).
- `server/api/tests/unit/websec/test_websec_bff.py::test_absolute_timeout_thirty_days` fails when run alone (passes
  in the full parallel run).
Nothing marked xfail. L2/L3 not run yet.
