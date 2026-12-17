# Progress (work/membership)

Working notes so the implementation can be continued; delete at archive.

## Done (ticked in tasks.md)
1.1, 1.2, 1.3, 2.1, 2.2, 2.4, 3.2.

## Done in code, task still open (needs L2/L3 or docs)
- 2.3 suspension: `security.devices.end_user` (web/gate sessions, desktop offline sessions via kc-sessions) wired as
  the default hook of `identity.service.membership()`; L1 green; L2 on slot 4 open.
- 3.1 Keycloak membership path removed from keyconnect-api; kc-sync/events settings removed from api, modules,
  `.env.example`s, `ops/dev-env.sh`. Still to check: docs pages, L2 tests that use `/internal/keycloak-events`.
- 3.3 realm export (no roles/groups/kc-sync/listener, registration + verifyEmail + SMTP placeholders), realm-sync
  runs `realm-cleanup` (keyconnect-api image job) first; L1 green; L2 upgrade of a 0.4 realm open.
- 3.4 `kcadmin` host gone from settings (`admin_hosts` = LiteLLM host only), gate, derive.py, every edge
  (caddy/nginx/traefik/front examples), verify checks, keycloak `KC_HOSTNAME_ADMIN`; L1 green; example CI legs open.

## Next
L2 seam for membership (tests/integration create groups/roles in Keycloak today; plan: a `membership` jobs
subcommand run in the api container, or wait for change 2's plugin routes), test example needs a mail catcher
(mailpit) for sign-up verification, then 2.3/3.3/4.1 L2 on slot 4, 4.2/4.3 docs + CHANGELOG, 5.0 L3, 5.1 full L2.
Then change `group-admins-and-admin-plugin`.

## Test state (L1 `uv run pytest server ops/deploy`)
1855 passed, 2 skipped; known failing, not caused by this change (fail on the base commit too):
- `ops/deploy/tests/test_examples.py::test_index_links_every_example_and_the_spec_lists_them` (all-external example
  missing from the examples index).
- `server/api/tests/unit/websec/test_websec_bff.py::test_absolute_timeout_thirty_days` fails when run alone (passes
  in the full parallel run).
Also failing before this work (other open changes' files / CI layout), not touched here:
`tests/release/test_release_set_version.py::test_every_tracked_file_with_the_current_version_is_covered` (version
string in open openspec changes, mockups), `tests/release/test_release_workflows.py` (2: codeql workflow,
admin-mock CI job). Nothing marked xfail. L2/L3 not run yet.
