# web

Full admin web console mockup (Keycloak admin role only). All user views plus the admin console. Serve this folder statically. Members get a pointer to the desktop app (`mockups/app/`).

| File | Purpose |
|---|---|
| `index.html` | Entry; loads tokens, base, components CSS, uPlot CSS, `js/app.js`. |
| `styles/tokens.css` | Only file with raw colour/size literals. Themes `dark`, `light`, `contrast`. |
| `styles/base.css` | Reset, typography, layout utilities (`row`, `stack`, `grid-*`). |
| `styles/components.css` | Shell, buttons, forms, tabs, badges, panels, quota bars, tables, overlays, mockup panel. |
| `js/app.js` | Admin-only gate in `renderBody` (non-admins see desktop-app pointer); hash router (`ROUTES`), app `state`, shell + nav, event delegation (`data-action`), overlays, toasts, mockup controls (state/role). |
| `js/lib/html.js` | `html` tagged template with escaping, `raw`, `cls`. JSX-like semantics for 1:1 React port. |
| `js/lib/format.js` | Number/currency/token/duration formatters. |
| `js/lib/charts.js` | `chart` (uPlot, token-themed), `gauge`, `scatter`, `barList`; `mountCharts` after render. |
| `js/components/ui.js` | Reusable component functions (inventory in `ui-contract.md`). |
| `js/data/mock.js` | Mock fixtures: users, Keycloak groups, accounts per plan type, keys, events, catalog, updates, audit, routing, policy. |
| `js/data/models-snapshot.js` | Real models.dev snapshot (trimmed) used for model metadata. |
| `js/views/user.js` | Sign-in, overview, usage dashboard, models (benchmarks + quota), API keys, connect tools, notifications, settings; `myCapacity`, `reserveOf`. |
| `js/views/accounts.js` | Account list, detail tabs (overview, plan-dependent sharing editor, guests, usage, settings), connect wizard. |
| `js/views/admin.js` | Admin console: overview, users and groups (visibility scopes, limits), all accounts, sharing and limits, model catalog, routing, gateway updates, audit log, system settings. |
| `vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT), uPlot (MIT). |
