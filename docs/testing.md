# Generated test scenarios

Hand-written tests cover the cases someone thought of. Two generators widen that, both deterministic (same rows on
every run, so a failing row number names the same world in CI):

| Method | What it generates | Where |
|---|---|---|
| Combinatorial, pairwise (2-way covering array) | Desktop worlds: every pair of factor levels in at least one row | `client/e2e/model/`, `client/e2e/model.spec.ts` (L3, fake `/api/app/*`) |
| Model-based, state machine | Ask and gift lifecycle paths: every transition, crossed with every asker/owner relation | `tests/integration/test_model_asks.py` (L2, real stack) |

Both use equivalence classes with boundary values as factor levels, and an oracle derived from `openspec/specs/`.

## Sources

- Pairwise / t-way: NIST SP 800-142 *Practical Combinatorial Testing* (Kuhn, Kacker, Lei); NIST studies: most
  failures involve one or two factors, so all pairs catch most interaction faults at a fraction of the exhaustive
  count. Generator: AETG-style greedy (Cohen et al., 1997) with forbidden pairs as constraints.
- Model-based: test paths from a finite state model with a transition-coverage criterion (Weißleder, *Test Models
  and Coverage Criteria for Automatic Model-Based Test Generation with UML State Machines*; Chow's switch-0 cover).
- Combining both (abstract paths × combinatorial data): Nguyen et al., *Combining model-based and combinatorial
  testing for effective test case generation*, ISSTA 2012.
- Technique choice per requirement shape (EP + BVA, decision table, state transition): ISTQB, as in the
  `scenario-design` skill.

## Desktop world model (L3)

Factors and levels (`client/e2e/model/world.ts`, `FACTORS`):

| Factor | Levels | Why these |
|---|---|---|
| team | one, ask_only | home group alone / plus an ask-only group (picker sections) |
| own | 0, 1, 4 | empty state / one / more than the top 3 |
| ownState | active, needs_login, paused, unknown | the four badges of an own account |
| plan | subscription_window, metered, unlimited | percent, dollars, no reading |
| left | none, 0, 14, 15, 16, 100 | running low at <= 15 (BVA), out, not measured |
| received | none, active, almost_gone | gift bar warn/danger at >= 90 % |
| askable | 0, 2, 7 | "Nobody ... sharing yet" / list / "See all 7" |
| outOpen | 0, 4, 5 | Ask disabled at 5 (BVA) |
| incoming | 0, ok, no_room, usd | ask card variants |
| spare | 0, 1, 5 | queue spare tokens, singular/plural, top 3 + more |
| names | short, long | longest allowed names, unbreakable email, non-ASCII |
| look | mac, win, gnome | popover look per platform |

Constraints (`FORBIDDEN`): no own-account levels without an own account; no reading on unlimited plans or unknown
usage; an incoming ask needs an own account with gifts, dollars only on metered. Exhaustive: 839,808 worlds;
the covering array: 32 rows (the spec asserts every feasible pair is covered and no forbidden pair appears).
"No home team" (many/none) sits outside the array as two fixed rows.

Oracle per row: the model predicts the empty state, start buttons, queue, spare count, running-low banner, own badge,
gift bar danger, Asks count, the 5-open-asks hint and disabled Ask buttons, "See all N", ask-only picker section,
"Nothing left to give", dollar Yes. Invariants on Accounts, Asks, the Ask picker and Settings: no text outside the
popover, no clipped or wrapping control, no text spilling out of its box, no `undefined`/`NaN`/`null`/em dash, axe
WCAG 2.2 AA, no page error or CSP violation.

Setup and account screens (keep-server-on-sign-in, desktop-remember-servers) have their own small array
(`SETUP_FACTORS`: session first run / first run with server / signed out / Other server / Add account, remembered
accounts none / one / two servers / two people, local server found or not, pending link, names, look; 22 rows): the
A1 card, "Sign in to KeyConnect" with the remembered accounts or the server as small text, the wizard's Sign in step,
"Other server" prefilled, the Settings account list with Add account and its "Finish in your browser" sheet, plus the
same invariants. Its first run found a long server name widening the sign-in screen (fixed with a
`minmax(0, 1fr)` column).

Run: `npm run test:ui --prefix client -- model.spec.ts` (all three themes).

## Ask lifecycle model (L2)

States: none, open, yes (gift active), no (under a day), no_day, expired, closed (account disconnected), stopped.
27 transitions (`MODEL`), each with the HTTP status and the spec scenario that predicts it, including boundary
asks (0, 12, 5, 50, 55 %, message 200/201 characters), answers by the wrong person, over the asked amount, off
step, after expiry (7 d), the 23 h / 25 h "said no" cooldown, disconnect and stop. Each transition is reached by the
shortest path from none and run for three linked relations (same home group, ask-only asker, ask-only owner): 81
paths; after every step the asker's view of the ask is checked. Unlinked (404) and no home group (403) relations are
refused outright.

Run: `KC_STACK_UP=1 uv run pytest tests/integration/test_model_asks.py` on a test stack.

## First run (2026-11-30)

L2: 84 passed; the server follows the lifecycle in all three relations. D6: an amount of 0 is refused by the
body schema with FastAPI's 422 `{"detail": ...}` instead of the KeyConnect 400 error envelope.

L3: all oracle predictions hold; the invariants found these defects:

| # | Defect | Rows | Severity |
|---|---|---|---|
| D1 | Every start logs a CSP violation: the injected `vendor/icons.svg` carries `style="display:none"` (`style-src 'self'`) | all | low |
| D2 | A long account name widens every queue row past the card; the move buttons leave the popover | 16 (long names) | medium |
| D3 | Ask picker: a long tile title widens its grid column; the second column is cut off | 4 | medium |
| D4 | An unbreakable provider email under the account name runs into "N% left" | 12 | low |
| D5 | Asks with every control disabled (5 open asks): the scrolling body has nothing focusable, keyboard users cannot scroll it (axe `scrollable-region-focusable`, matters in WebKit) | 5 | low |

D1-D5 fixed in the next release (icon sprite without the inline style, `minmax(0, 1fr)` columns, `overflow-wrap: anywhere`,
focusable labelled body); the suites are green since. D6 (422 vs the 400 envelope for amount 0) is open.
