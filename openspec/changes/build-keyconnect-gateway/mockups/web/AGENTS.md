# web

Web frontend mockup. Only `/` (landing page) is public; signed-out visitors are redirected there; signed-in visitors see "Dashboard" instead of "Sign in". Dashboard: Home (app download, Open in app), Metrics tabs `/metrics`, `/metrics/{cost,performance,reliability,accounts,people}` (scope Me / My group; admins All groups + group filter), admin console `/admin/*`, `/accounts/:id`. Security model: design D14.

| File | Purpose |
|---|---|
| `index.html` | Entry; loads tokens, base, components CSS, uPlot CSS, `js/app.js`. |
| `styles/tokens.css` | Only file with raw colour/size literals. Themes `dark`, `light`, `contrast`. |
| `styles/base.css` | Reset, typography, layout utilities (`row`, `stack`, `grid-*`). |
| `assets/` | `app-dark.png`, `app-light.png`: real screenshots of the desktop app mock for the landing page (swapped by theme via `.only-dark`/`.only-light`). |
| `styles/components.css` | Landing (`.lp-*`), shell, buttons, forms, tabs, badges, panels, quota bars, tables, overlays, mockup panel. |
| `js/app.js` | Auth gate in `render` (`meta.public` only for Sign in; `state.signedIn`, `sign-out`); `ROUTES` (login, 6 metrics tabs, admin), `NAV_USER` (Metrics section) + `NAV_ADMIN`; `renderBody` gates `meta.admin` routes; shell, event delegation (`data-action`), overlays, toasts, mockup controls (state/role). |
| `js/lib/html.js` | `html` tagged template with escaping, `raw`, `cls`. JSX-like semantics for 1:1 React port. |
| `js/lib/format.js` | Number/currency/token/duration formatters. |
| `js/lib/charts.js` | `chart` (uPlot, token-themed), `gauge`, `scatter`, `barList`; `mountCharts` after render. |
| `js/components/ui.js` | Reusable component functions (inventory in `ui-contract.md`). |
| `js/data/mock.js` | Fixtures: users (one `group` each), `groups` (tenants), `groupOf`, `groupUsers`, `groupAccounts`, accounts per plan type, events, catalog, updates, audit, routing, policy. |
| `js/data/models-snapshot.js` | Real models.dev snapshot (trimmed) used for model metadata. |
| `js/views/user.js` | `myCapacity`, `reserveOf` capacity helpers. |
| `js/views/welcome.js` | `landing` (public: hero, app screenshot, how it works, why, final CTA, `lp-jump` smooth scroll) and `home` (desktop app download per OS via `PLATFORMS` + `detectOS`, `dl-os`, `open-app` one-time code hand-off). |
| `js/views/metrics.js` | Metrics tabs `overview`, `cost`, `performance`, `reliability`, `accountsView`, `people`; shared `head` (scope, range, full-metrics link); `scopeOf` clamps members to their group, `all` admin-only. |
| `js/views/accounts.js` | Account detail for admins (overview, sharing editor, guests, usage, settings tabs); `splitBar`. |
| `js/views/admin.js` | Admin console: overview, groups and users, all accounts, sharing and limits, model catalog, routing, gateway updates, audit log, system settings. |
| `vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT, incl. `brand-apple`, `brand-windows`, `terminal-2`), uPlot (MIT). |
