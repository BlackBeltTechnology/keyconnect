# web

Web client mockup. Every page needs a Keycloak session (no public page; signed out goes to Keycloak's login, previewed at `/keycloak`). `/` redirects to `/metrics`. Pages: `/api` API access, `/download` Desktop app, Metrics tabs `/metrics`, `/metrics/{cost,performance,reliability,accounts,people}` (scope Me / My group; admins also All groups + group filter). No admin routes or admin links (D17). Open asks show as a count with "Answer in the desktop app" (sidebar Desktop app badge, Desktop app page, Metrics → Accounts); sharing actions are desktop-only. Security model: design D14.

| File | Purpose |
|---|---|
| `index.html` | Entry; loads `js/theme-boot.js` (before CSS), tokens, base, components CSS, uPlot CSS, `js/app.js`. No inline script (CSP, C6). |
| `js/theme-boot.js` | Classic script: applies saved `kc-theme-pref` (or system theme) to `<html data-theme>` before first paint. |
| `styles/tokens.css` | Only file with raw colour/size literals. Themes `dark`, `light`, `contrast`. |
| `styles/base.css` | Reset, typography, layout utilities (`row`, `stack`, `grid-*`). |
| `assets/` | `app-dark.png`, `app-light.png`: real screenshots of the desktop app mock for the login page (swapped by theme via `.only-dark`/`.only-light`). |
| `styles/components.css` | Login (`.lg-*`), shell, buttons, forms, tabs, badges, panels, quota bars, tables, overlays, mockup panel. |
| `js/app.js` | Hash router, `state`, shell, event delegation. Routes: `/` redirects to `/metrics`; `/keycloak` (bare, `meta.public`) = Keycloak login theme preview; `/api` API access; `/download` Desktop app (nav badge = open asks); metrics tabs. No auth gate in the mockup; `sign-out` goes to `/keycloak`. `submit` routes `form[data-form]` to `welcome.submitLogin`. `demoPanel` (state, role; login-theme note on `/keycloak`). |
| `js/lib/html.js` | `html` tagged template with escaping, `raw`, `cls`. JSX-like semantics for 1:1 React port. |
| `js/lib/format.js` | Number/currency/token/duration formatters. |
| `js/lib/charts.js` | `chart` (uPlot, token-themed), `gauge`, `scatter`, `barList`; `mountCharts` after render. |
| `js/components/ui.js` | Reusable component functions (inventory in `ui-contract.md`), incl. `asksNote(n)` (open asks count + "Answer in the desktop app"). |
| `js/data/mock.js` | Fixtures: users (one `group` each), `groups` (tenants), `groupOf`, `groupUsers`, `groupAccounts`, accounts per plan type, `keys` (`sk-kc-` prefixes), events, `openAsks`, policy. |
| `js/data/models-snapshot.js` | Real models.dev snapshot (trimmed) used for model metadata. |
| `js/views/user.js` | `myCapacity`, `reserveOf` capacity helpers. |
| `js/views/welcome.js` | `login`: Keycloak login theme preview (brand panel with `quotaBars` animated background, app screenshot, theme toggle; sign-in form, errors, OTP step; identity-provider buttons shown only when configured; success goes to `#/metrics`). `download`: web client Desktop app page (open asks note, `PLATFORMS`, OS switch, Open in app = `keyconnect://open?server=...` with the server address only (C2), server address, all-installers table). See design D12, D14. |
| `js/views/metrics.js` | Metrics tabs `overview`, `cost`, `performance`, `reliability`, `accountsView`, `people`; shared `head` (scope, range, refresh); Accounts tab shows the open asks note; `scopeOf` clamps members to their group, `all` admin-only. |
| `js/views/accounts.js` | `splitBar` (used by Metrics → Accounts) + sharing actions. Admin account detail removed (D17). |
| `js/views/api.js` | API access page `apiAccess`: base URL, personal keys table (`keys`), copy-only snippets per tool (`TOOLS` pi, Claude Code, Codex, SDK); never writes tool configs (design D4). |
| `vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT, incl. `brand-apple`, `brand-windows`, `terminal-2`), uPlot (MIT). |
