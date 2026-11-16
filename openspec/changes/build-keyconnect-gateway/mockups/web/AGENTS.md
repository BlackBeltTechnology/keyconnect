# web

Web frontend mockup. Everyone: Metrics (`/`, scope Me / My group; admins also All groups + group filter). Admin role: admin console (`/admin/*`, `/accounts/:id`). Account management, requests, keys and tool setup live in the desktop app (`../app/`). Serve this folder statically.

| File | Purpose |
|---|---|
| `index.html` | Entry; loads tokens, base, components CSS, uPlot CSS, `js/app.js`. |
| `styles/tokens.css` | Only file with raw colour/size literals. Themes `dark`, `light`, `contrast`. |
| `styles/base.css` | Reset, typography, layout utilities (`row`, `stack`, `grid-*`). |
| `styles/components.css` | Shell, buttons, forms, tabs, badges, panels, quota bars, tables, overlays, mockup panel. |
| `js/app.js` | `ROUTES` (login, metrics, admin), `NAV_USER` (Metrics) + `NAV_ADMIN`; `renderBody` gates `meta.admin` routes; shell, event delegation (`data-action`), overlays, toasts, mockup controls (state/role). |
| `js/lib/html.js` | `html` tagged template with escaping, `raw`, `cls`. JSX-like semantics for 1:1 React port. |
| `js/lib/format.js` | Number/currency/token/duration formatters. |
| `js/lib/charts.js` | `chart` (uPlot, token-themed), `gauge`, `scatter`, `barList`; `mountCharts` after render. |
| `js/components/ui.js` | Reusable component functions (inventory in `ui-contract.md`). |
| `js/data/mock.js` | Fixtures: users (one `group` each), `groups` (tenants), `groupOf`, `groupUsers`, `groupAccounts`, accounts per plan type, events, catalog, updates, audit, routing, policy. |
| `js/data/models-snapshot.js` | Real models.dev snapshot (trimmed) used for model metadata. |
| `js/views/user.js` | Sign-in and Metrics dashboard (`usage`, scope segmented `metrics-scope`); `myCapacity`, `reserveOf`. |
| `js/views/accounts.js` | Account detail for admins (overview, sharing editor, guests, usage, settings tabs); `splitBar`. |
| `js/views/admin.js` | Admin console: overview, groups and users, all accounts, sharing and limits, model catalog, routing, gateway updates, audit log, system settings. |
| `vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT), uPlot (MIT). |
