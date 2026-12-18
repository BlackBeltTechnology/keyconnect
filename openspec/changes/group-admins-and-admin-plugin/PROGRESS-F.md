# Stream F progress (group accounts page, shared order logic, A's open verifies, one CSS set, docs)

Branch `work/ga-f-group`, test slot 2 (taken down), no migration. Delete at archive.

## Done (ticked with Done notes in tasks.md)
- 9.10 web part: routes `routes/web/groupaccounts.py`, page `/group/accounts` + nav, L1/vitest/L3. 9.10 stays open
  for the plugin's "group account" option (not built; the plugin also shows an owner-less account as "Shared with all
  groups").
- Shared order logic: `groupadmin/views` on `spare_order.sentence/preview/parts`, preview on `rules.validate_order`,
  `spare_order.ALIASES` (D6 rollback order reads "Most room left first").
- 3.3 (review D27; refused audit rows capped, https-only sign-in links), 4.3, 5.3, 5.5, 5.6 (`review/rubric-5.6.md`),
  6.14, 8.1, 8.15, 8.6, 9.8.
- One CSS set: `surfaces.css` without its polish.css copy, `polish.css` last (mock order); computed styles of 13,004
  elements identical; `pages.visual.spec.ts` baselines green.
- Bug found by the stack L3: a spare-order save answered with sorted keys stayed "Not saved yet" and lost its strategy
  (web and plugin); fixed.

## Notes for the user
- Pre-existing: `metrics-charts.visual`/`quota-bar.visual` baselines (324 vs 328 px), 33 mypy errors,
  `ops/deploy/tests/test_examples.py::test_index_links_every_example_and_the_spec_lists_them`.
- `ops/test-stack.sh N down -v` with `KC_OVERLAY` left the overlay's `fake-oauth`, `litellm-fault`, its volume and
  network (removed by hand for slot 2).
- `ops/.env` needed `LITELLM_SALT_KEY` (`ops/dev-env.sh` appended it; untracked).
