---
name: keyconnect-design
description: "Design or change any KeyConnect UI (sign-in page, web client, LiteLLM plugin, desktop app, mocks) in the project's one visual style: orange key, quiet neutrals, few words. Use on 'design a page', 'add a screen', 'make it look good', 'mock this', 'fix this layout', a UI screenshot with feedback, or any edit to CSS, icons, components or visible text."
---

# KeyConnect design

One look for every surface. The **sign-in page is the reference**: a new screen should look like the page that follows it.
Rules and tokens: `ui-contract.md` (read it first). Live examples: `mockups/admin-surfaces/style.html`.

## Loop
1. **Look.** Open the sign-in page, the style guide and the current screen. Name what the screen is for in one sentence and
   its one main action.
2. **Reuse.** Component from `components/ui.js`, pattern from `system.css`, icon from `vendor/icons.svg` (Tabler), provider
   logo via `providerMark()`. Missing? Take the pattern from shadcn/ui on Base UI (MIT), with our tokens. Never invent one.
3. **Mock** in `mockups/admin-surfaces/` with real cases: none, one, many (10+), long names, an error, a new item arriving.
4. **Score:** `NODE_PATH=tests/e2e/node_modules node mockups/admin-surfaces/score/score-admin.cjs <mock url>`.
   Gates 0, rubric 100%. A rule that is wrong gets fixed with a reason, never deleted to pass.
5. **Look again** at 1440 and 375, dark and light. The score does not see dull, crowded or uneven. Compare side by side with
   the sign-in page and fix what looks foreign.
6. **Show the user** the link. After approval build it, then run the L3 suites.

## Feedback becomes a rule
When the user says something looks wrong: fix it, find the same fault on the other pages, add a check to `score-admin.cjs`
that fails on the old version, and write the rule in `ui-contract.md` if it is new. Add one line below.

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

## Before you finish
- [ ] One amber button; no amber on people, titles or borders
- [ ] Every word needed? Remove a sentence and see if anyone would miss it
- [ ] Only tokens; no new colour, size, font or icon set
- [ ] One name per state on every page
- [ ] Keyboard, focus and screen reader work; 44px touch targets on a phone
- [ ] Contract, OpenSpec change and docs updated in the same step
