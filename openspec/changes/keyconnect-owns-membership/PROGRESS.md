# Progress (work/membership)

Working notes so the work can be continued; delete at archive. Scope: this change only (group-admins-and-admin-plugin
is split across other agents).

## Tasks
Done (ticked, with evidence in tasks.md): 1.1, 1.2, 1.3, 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3, 3.4, 4.1, 4.2, 4.3, 5.0.
Open: 5.1 (full L2 + conformance green). Last full run on slot 4 (fresh `ops/test-stack.sh 4 up --build`):
658 passed, 89 skipped, 9 failed:
- 4 need `ops/.backup-identity.txt`, which this worktree does not have (`ops/dev-env.sh` writes it together with
  `ops/.env`): `test_release_backup.py` (3), `test_sync_secrets.py::test_images_hold_no_test_secret`.
- 1 fails on the base commit's gate policy, not this change: `test_websec_litellm_sso.py::
  test_management_paths_reach_litellm_only_on_the_gateway_host` (expects KeyConnect-owned LiteLLM writes to pass
  the gate; group-admins-and-admin-plugin D10/D11 refuses them).
- 4 passed when re-run alone (order/timing): `test_web_session.py::test_e408...`, `test_websec_downloads.py` (2),
  one `test_faux_matrix.py` gemini case.

## Test state
- L1 Python `uv run pytest server ops/deploy`: 1869 passed, 2 skipped, 1 failed (pre-existing
  `ops/deploy/tests/test_examples.py::test_index_links_every_example_and_the_spec_lists_them`).
- L1 web `npm test --prefix server/web`: 77 passed.
- Deployment example legs `uv run pytest tests/examples -m examples` (KC_EXAMPLE_TAG=s4): 16 passed.
- L3 `tests/e2e` on slot 4: 212 passed + reruns of the 8 failing specs green (people, sync F316, websec, passkeys);
  admin mock config: 140 passed. `membership.spec.ts` (5.0): 3 passed.
- Upgrade from 0.4 (`KC_UPGRADE_TEST=1 ... test_upgrade_from_040.py`): passed, incl. rollback.
- Also failing before this work (not touched): `tests/release/test_release_set_version.py::
  test_every_tracked_file_with_the_current_version_is_covered` (version string in open openspec changes, mockups),
  `tests/release/test_release_workflows.py` (2).

## Notes for whoever continues
- Alembic head: `0006` (`0006_membership_records.py`).
- L2/L3 set people, groups and roles through `python -m keyconnect_api.jobs membership <op>` (`identity/cli.py`;
  helpers `tests/integration/kcmembership.py`, `tests/e2e/membership.ts`).
- The plugin's "Welcome to KeyConnect" landing (5.0 wording) is group-admins-and-admin-plugin's page; 5.0 checks the
  first admin through the web client.
- Slot 4 is down (`ops/test-stack.sh 4 down -v`), no leftovers of this worktree.
