# 5.6 rubric score: web client "My group" (real pages, stream F)

Pages: Members, Group accounts, Spare order, Sharing, Audit, the invitation card and the join page, built web client
with the real CSS and JS on the shared mock API (`tests/e2e/pages.visual.spec.ts` baselines, 1440 and 390 px, light
and dark) and on the slot-2 stack (`tests/e2e/group-admin-stack.spec.ts`). Rubric: frontend-mockup-loop
(`score_mockup`), each line for both themes.

| Criterion | Result | Evidence |
|---|---|---|
| Contrast (WCAG AA), light and dark | PASS | axe WCAG 2.2 AA, 0 violations on every group page, dialog and the join page in `group-admin.spec.ts` (desktop-light, desktop-dark, phone; 74 tests) and on the stack (`group-admin-stack.spec.ts`). |
| Responsive, touch targets | PASS | no horizontal overflow on every page (invariants), phone row actions >= 44 px incl. Group accounts (`phone: row actions keep the touch size`), dialog buttons in view; 390 px baselines. |
| Hierarchy | PASS | one primary action per page (Add person, Connect account, Save order); "Sign in again" is the only filled row action; Disconnect/Remove red. |
| Spacing | PASS | token scale only (`--space-*`); the note under Group accounts keeps `--space-4` (L3 check); actions line up across rows (L3 check). |
| Token fidelity | PASS | no hex or rgb colours outside `tokens.css` (`base`, `components`, `app`, `surfaces`, `polish`: 0); radii and spacing are `var(--...)`. |
| Anti-slop | PASS | the approved mock's own look (Geist, warm accent, quiet tables), not a template. |
| Console | PASS | no errors or warnings on 14 pages x light/dark (only Vite's dev HMR socket, which does not exist in the built client). |

Score: 7/7 in both themes. Spare-order editor scorer (`mockups/admin-surfaces/score/score-order.cjs`): axe gate pass,
rubric 126/126.

Notes, not failures: on a phone the preview panel still says "With the order on the left" although it sits below
(copy from the approved mock).
