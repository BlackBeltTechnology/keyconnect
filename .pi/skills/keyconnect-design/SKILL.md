---
name: keyconnect-design
description: "Design or change any KeyConnect UI (sign-in page, web client, LiteLLM plugin, desktop app, mocks) in the project's one visual style: orange key, quiet neutrals, few words. Use on 'design a page', 'add a screen', 'make it look good', 'mock this', 'fix this layout', a UI screenshot with feedback, or any edit to CSS, icons, components or visible text."
---

# KeyConnect design

One look for every surface. The guidance is the text below, not any existing page: pages can drift or have faults.
Exact values: `server/web/public/styles/tokens.css`. Detailed rules: `ui-contract.md` (read it too).

## Always
1. **Reuse first.** Search the component map before writing a component or style. Say what you reuse or why nothing fits.
2. **One fix per round**, compared with the version before.
3. **Evidence.** A finding names page, width, theme, element and rule. No evidence, no finding.
4. **Behaviour stays.** Routes, ids (also Keycloak's form ids), field names, navigation labels, shortcuts and test ids
   change only with the user's yes. Never weaken a test to make it pass.
5. **Accessibility wins** over a design wish.

## The style in words
**Calm, precise, technical.** A quiet workshop tool with one warm light on. Near-black (or near-white) surfaces, crisp
type, thin lines, and a single amber that always means "this one". It earns trust by leaving things out. It is not
playful, glossy, corporate blue or "AI purple".

**Colour.** About 95% of a view is neutral: cool zinc greys with a trace of blue, close to each other in brightness, so
areas separate softly. Dark: page `#111113`, panel `#18181b`, never pure black. Light: page `#f7f7f8`, near-white panels.
Text has three steps: bright for titles and values, grey for explanations, fainter grey for footnotes.
Amber is warm and solid: honey orange with near-black text in dark, burnt orange with white text in light. A view has one
large amber area, the main action. Beyond that, amber is only the key mark, the current page, focus, a waiting count and
small underlined text links. Teal and warm stone appear only in data, beside amber.

**Type.** Geist, a clean and slightly technical sans. Hierarchy comes from size and grey, not from many weights: 600 for
titles, 500 for labels and buttons, 400 for the rest. Titles are large, tight and short (26px, tracking -0.02em); a
statement headline goes to 44px, tracking -0.03em, on two lines. Under a title: one grey line of 14px. Labels 13px, fine
print 12px. Numbers and ids in Geist Mono.

**Layout.** One left edge: title, line, labels, fields and buttons all start on it. Content is a narrow column in a lot of
empty space (a form is 380px wide) and sits straight on the page, without a box around it. Two areas are split by one
hairline and a small step in background, not by a gap or shadow.
Rhythm on the 4px grid: 4px label to field, 8px title to its line, 12px between fields, 24px between blocks.

**Shape and depth.** Everything is flat with 1px borders. Radius 6px on controls and the mark, 8px on panels; pills only
for data bars and counts. A soft, wide shadow only on what floats. No gradients on surfaces, no glow, no glass, no side
stripes.

**Controls.** Fields are 34px high with a visible grey border and the label above. The main button is 44px high in a
form, full column width, solid amber, icon plus one or two words. The alternative is the same width but 34px, dark grey
and bordered, so nobody wonders which is first. Icon buttons have no border until hover. Icons are thin-line Tabler, 18px,
in the text colour, and stand beside words.

**The mark.** A small orange square (26px, 6px radius) with a line-drawn key, then "KeyConnect" in 16px semibold. It is the
only ornament of the working UI.

**Atmosphere.** Only on an entrance page (sign-in, join, first start): thin rounded bars in amber, teal and stone,
the product's own quota bars, breathing slowly behind the content and fading out toward the text; and a real screenshot
of the product, never an illustration or stock picture. Working pages have no background decoration.

**Voice.** Short, plain, confident. "Sign in." "Use your company account." "One team. Every AI subscription." Buttons are
verbs. No exclamation marks, no marketing in the working UI, no explaining what the screen already shows.

**On a phone.** The same page in one column with 24px side margins: decoration shrinks or goes, text and buttons keep
their size.

## Align an existing page
1. **Audit first, no edits.** Screenshot 1440 and 375, dark and light. List where the page differs from each paragraph
   above, and every interaction: trigger, what changes, where, how it is undone.
2. Remove before you add: extra amber, boxes, shadows, badges, sentences.
3. Change in this order and stop when it fits: type, colour, spacing, states, motion, layout.
4. Replace raw values with tokens and own components with shared ones.

## Loop
1. **Look.** Read "The style in words", then open the current screen. Name what the screen is for in one sentence and
   its one main action.
2. **Reuse.** Run `.pi/skills/keyconnect-design/scripts/components.sh` (the component map, printed from the code) before
   every page, not once per session. Two kits: `server/web/src/components/ui.js` (plain JS) and
   `server/web/src/plugin/ui/` (React, plugin islands); use the one the page already uses. Patterns: `system.css`. Icons:
   `vendor/icons.svg` (Tabler). Every table is the one Data Table (`table()`, `DataTable`), never a hand-written `<table>`. Missing? Take the pattern from shadcn/ui on Base UI (MIT), with our tokens. Never invent one.
3. **Mock** in `mockups/admin-surfaces/` with real cases: none, one, many (10+), long names, an error, a new item arriving.
   For a new kind of screen without a pattern, show two or three clearly different layouts first; the user picks.
4. **Measure.** `NODE_PATH=tests/e2e/node_modules node mockups/admin-surfaces/score/score-admin.cjs <mock url>`.
   Gates 0, rubric 100%. A rule that is wrong gets fixed with a reason, never deleted to pass. axe misses wrong ARIA: check
   name, role and state of custom controls in the accessibility tree yourself.
5. **Use it.** Do every interaction in a real browser. Look for: control missing, nothing happens, only partly works,
   wrong element changes, appears in the wrong place, can't be undone.
6. **Critique.** Give the screenshots (1440 and 375, dark and light) and "The style in words" to a subagent that did not
   write the code. It judges the picture first, then looks for the cause in the code. It answers per paragraph: fits or
   not, where, why. Also ask what models tend to miss: can people undo, go back, and work fast when they use it daily?
7. **Repair one thing per round.** Worst first: accessibility, broken behaviour, then style. Fix the cause in the shared
   component or token, render again, and look at the other pages that use it. Something else got worse? Undo. Keep a short
   log (problem, change, kept or undone) and read it before the next round.
8. **Stop** when all passes, after 5 rounds, or after 2 without improvement. Keep the best version, not the last, and
   say what still fails.
9. **Show the user** the link and the log. After approval build it, search for new duplicates, delete what nothing uses,
   then run the L3 suites.

## Honest design
Design for the person's autonomy, privacy and informed choice.
- No false urgency, guilt wording or preselected sharing. "No thanks" is as easy to find as "Yes".
- Say what others will see or use, and what a change costs, before the person confirms.
- Real or clearly made-up mock data; never invented reviews, customers or usage numbers in the product.

## Feedback becomes a rule
When the user says something looks wrong: fix it, find the same fault on the other pages, add a check to `score-admin.cjs`
that fails on the old version. Only when no check can cover it, write the rule in `ui-contract.md`. Add one line below.

| Feedback | Rule |
|---|---|
| "The site shifts when I open one" | Opening a panel never moves the page; scroll position is kept |
| "On click everything flashes" | Update in place, never rebuild the page |
| "What if there are 10 to 15 providers?" | A list that grows is a searchable picker, not a select |
| "Better UI than this banner" | Notification card plus the error at its source, no banner |
| "What if 10 arrive? A new one?" | One card, newest first, marked New |
| Sidebar badge and marker looked wrong | One line per item, filled current row, round solid count |
| "Callback instead of address pasting?" | Never ask for work the app can do; the manual way is only a fallback |
| "No unnecessary texts" | Page intro at most 80 characters; no how-to-click text |
| "The sign in page is not your guidance!" | Describe the style in words; never point at a page as the reference |

## Before you finish
- [ ] One amber button; other amber only where "Colour" allows it, never on people, titles or borders
- [ ] Every word needed? Remove a sentence and see if anyone would miss it
- [ ] Only tokens; no new colour, size, font or icon set
- [ ] No second component for something the map already has
- [ ] Every interaction tried in the browser, not only seen in a screenshot
- [ ] One name per state on every page
- [ ] Keyboard, focus and screen reader work; 44px touch targets on a phone
- [ ] Contract, OpenSpec change and docs updated in the same step
