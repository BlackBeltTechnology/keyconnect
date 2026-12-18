# Stream F progress (group accounts page, shared order logic, A's open verifies, one CSS set, docs)

Branch `work/ga-f-group`, test slot 2, no migration. Delete at archive.

## Done
- 9.10 web: `/api/web/group/accounts*`, `/api/web/group/providers`, `/api/web/group/logins*`
  (`routes/web/groupaccounts.py` over `accounts.groupaccounts`); page `/group/accounts` + nav; L1
  `test_group_accounts_web.py` (8), vitest `group-accounts.test.ts` (10), L3 `group-admin.spec.ts` "group accounts".
  Plugin "group account" option for any group not built (open in 9.10).
- Shared order logic: `groupadmin/views` uses `spare_order.sentence/preview/parts`, preview route
  `rules.validate_order`; `spare_order.ALIASES` (D6 rollback order reads "Most room left first").
- One CSS set: `surfaces.css` lost its polish.css copy; `index.html` loads `polish.css` last (mock order). Proof:
  computed styles of 13,004 elements (14 pages x 1440/390 x light/dark) identical before/after; `pages.visual.spec.ts`
  baselines (40 shots) taken before, green after.

## Open
- 3.3 review text, stack L2/L3 on slot 2 (4.3, 5.3/6.14, 5.5, 8.1, 8.15), 5.6 rubric, examples legs, docs 8.6/9.8.

## Notes for the user
- Pre-existing: `metrics-charts.visual` and `quota-bar.visual` baselines fail (324 vs 328 px), 33 mypy errors.
