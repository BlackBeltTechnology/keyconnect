# mockups

Clickable mockup of the whole KeyConnect web frontend (user views + admin console). Plain ES modules, no build; serve the `web/` folder statically. Approved views get copied 1:1 into the live app (see `ui-contract.md`).

| File | Purpose |
|---|---|
| `web/index.html` | Entry; loads tokens, base, components CSS, uPlot CSS, `js/app.js`. |
| `web/styles/tokens.css` | Only file with raw colour/size literals. Themes `dark`, `light`, `contrast`. |
| `web/styles/base.css` | Reset, typography, layout utilities (`row`, `stack`, `grid-*`). |
| `web/styles/components.css` | Shell, buttons, forms, tabs, badges, panels, quota bars, tables, overlays, mockup panel. |
| `web/js/app.js` | Hash router (`ROUTES`), app `state`, shell + nav, event delegation (`data-action`), overlays, toasts, mockup controls (state/role). |
| `web/js/lib/html.js` | `html` tagged template with escaping, `raw`, `cls`. JSX-like semantics for 1:1 React port. |
| `web/js/lib/format.js` | Number/currency/token/duration formatters. |
| `web/js/lib/charts.js` | `chart` (uPlot, token-themed), `gauge`, `scatter`, `barList`; `mountCharts` after render. |
| `web/js/components/ui.js` | Reusable component functions (inventory in `ui-contract.md`). |
| `web/js/data/mock.js` | Mock fixtures: users, Keycloak groups, accounts per plan type, keys, events, catalog, updates, audit, routing, policy. |
| `web/js/data/models-snapshot.js` | Real models.dev snapshot (trimmed) used for model metadata. |
| `web/js/views/user.js` | Sign-in, overview, usage dashboard, models (benchmarks + quota), API keys, connect tools, notifications, settings; `myCapacity`, `reserveOf`. |
| `web/js/views/accounts.js` | Account list, detail tabs (overview, plan-dependent sharing editor, guests, usage, settings), connect wizard. |
| `web/js/views/admin.js` | Admin console: overview, users and groups (visibility scopes, limits), all accounts, sharing and limits, model catalog, routing, gateway updates, audit log, system settings. |
| `web/vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT), uPlot (MIT). |
