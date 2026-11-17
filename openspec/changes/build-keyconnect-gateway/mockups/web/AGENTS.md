# web

Web frontend mockup. `/` is the front page (public): Sign in when signed out, the same page shows the desktop app download when signed in. Everything else needs a session (redirect to `/`): Metrics tabs `/metrics`, `/metrics/{cost,performance,reliability,accounts,people}` (scope Me / My group; admins All groups + group filter), admin console `/admin/*`, `/accounts/:id`. Security model: design D14.

| File | Purpose |
|---|---|
| `assets/gateway-console.png` | Screenshot of LiteLLM's request logs page (v1.109.1), shown on the gateway console page. |
| `index.html` | Entry; loads tokens, base, components CSS, uPlot CSS, `js/app.js`. |
| `styles/tokens.css` | Only file with raw colour/size literals. Themes `dark`, `light`, `contrast`. |
| `styles/base.css` | Reset, typography, layout utilities (`row`, `stack`, `grid-*`). |
| `assets/` | `app-dark.png`, `app-light.png`: real screenshots of the desktop app mock for the login page (swapped by theme via `.only-dark`/`.only-light`). |
| `styles/components.css` | Login (`.lg-*`), shell, buttons, forms, tabs, badges, panels, quota bars, tables, overlays, mockup panel. |
| `js/app.js` | Hash router, `state`, shell, event delegation. Routes: `/` redirects to `/metrics`; `/keycloak` (bare, `meta.public`) = Keycloak login theme preview; `/api` API access; `/download` Desktop app; metrics and admin. No auth gate in the mockup; `sign-out` goes to `/keycloak`. `submit` routes `form[data-form]` to `welcome.submitLogin`. `demoPanel` (state, role; front-page note on `/keycloak`). |
| `js/lib/html.js` | `html` tagged template with escaping, `raw`, `cls`. JSX-like semantics for 1:1 React port. |
| `js/lib/format.js` | Number/currency/token/duration formatters. |
| `js/lib/charts.js` | `chart` (uPlot, token-themed), `gauge`, `scatter`, `barList`; `mountCharts` after render. |
| `js/components/ui.js` | Reusable component functions (inventory in `ui-contract.md`). `GATEWAY` base URL (local LiteLLM on localhost) and `gwLink` external deep link. |
| `js/data/mock.js` | Fixtures: users (one `group` each), `groups` (tenants), `groupOf`, `groupUsers`, `groupAccounts`, accounts per plan type, events, catalog, updates, audit, routing, policy. |
| `js/data/models-snapshot.js` | Real models.dev snapshot (trimmed) used for model metadata. |
| `js/views/user.js` | `myCapacity`, `reserveOf` capacity helpers. |
| `js/views/welcome.js` | `login`: Keycloak login theme preview (brand panel with `quotaBars` animated background, app screenshot, theme toggle; sign-in form, errors, OTP step; success goes to `#/metrics`). `download`: web client Desktop app page (`PLATFORMS`, OS switch, Open in app, server address, all-installers table). See design D12, D14. |
| `js/views/metrics.js` | Metrics tabs `overview`, `cost`, `performance`, `reliability`, `accountsView`, `people`; shared `head` (scope, range, full-metrics link); `scopeOf` clamps members to their group, `all` admin-only. |
| `js/views/accounts.js` | Account detail for admins (overview, sharing editor, guests, usage, settings tabs); `splitBar`. |
| `js/views/admin.js` | Admin console: overview, groups and users, all accounts, sharing and limits, model catalog, routing, gateway updates, audit log, system settings. `gatewayView` (`/admin/gateway`): gateway console launcher (`GW_AREAS` deep links), who-manages-what `OWNERS`, sync, access; Routing aliases read-only with gateway link; settings panel. See design D17. |
| `js/views/api.js` | API access page `apiAccess`: base URL, personal keys table (`keys`), copy-only snippets per tool (`TOOLS` pi, Claude Code, Codex, SDK); never writes tool configs (design D4). |
| `vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT, incl. `brand-apple`, `brand-windows`, `terminal-2`), uPlot (MIT). |
