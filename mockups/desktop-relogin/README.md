# Desktop relogin mock

Task 9.11 of `openspec/changes/archive/2026-12-30-group-admins-and-admin-plugin` (desktop-client "Sign in again from the account row",
"Sign in again outcomes"). Static, no build: open `index.html` in a browser.

- `styles/` and `vendor/fonts/` are copies of `client/ui/styles` and `client/ui/vendor/fonts`; the icon symbols used are
  inlined from `client/ui/vendor/icons.svg`, so the page also works from `file://`.
- The signed-out line (badge + "Sign in again") sits under the name; the last known usage stays, dimmed, with "Last known <time> ago". `.relogin` and `.stale` in `mock.css` are the proposed app rules.
- States: A accounts list, B browser login sheet, B2 device code sheet, C success note, D different account, E opened
  row. Pick one with the State select or the address, e.g. `index.html#state=d&theme=light`; Theme switches dark,
  light, high contrast. "Sign in again" on row A jumps to B.
- Check: `npx --prefix tests/e2e playwright test -c tests/e2e/desktop-relogin-mock.config.ts`.

Fixture people only (Ben Okafor, Ana Kovacs, `northwind.dev`).
