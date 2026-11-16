# web

Web frontend mockup. `/` is the front page (public): Sign in when signed out, the same page shows the desktop app download when signed in. Everything else needs a session (redirect to `/`): Metrics tabs `/metrics`, `/metrics/{cost,performance,reliability,accounts,people}` (scope Me / My group; admins All groups + group filter), admin console `/admin/*`, `/accounts/:id`. Security model: design D14.

| File | Purpose |
|---|---|
| `index.html` | Entry; loads tokens, base, components CSS, uPlot CSS, `js/app.js`. |
| `styles/tokens.css` | Only file with raw colour/size literals. Themes `dark`, `light`, `contrast`. |
| `styles/base.css` | Reset, typography, layout utilities (`row`, `stack`, `grid-*`). |
| `assets/` | `app-dark.png`, `app-light.png`: real screenshots of the desktop app mock for the login page (swapped by theme via `.only-dark`/`.only-light`). |
| `styles/components.css` | Login (`.lg-*`), shell, buttons, forms, tabs, badges, panels, quota bars, tables, overlays, mockup panel. |
| `js/app.js` | `submit` listener routes `form[data-form]` to `welcome.submitLogin`; auth gate in `render` (`meta.public` only for Sign in; `state.signedIn`, `sign-out`); `ROUTES` (login, 6 metrics tabs, admin), `NAV_USER` (Metrics section) + `NAV_ADMIN`; `renderBody` gates `meta.admin` routes; shell, event delegation (`data-action`), overlays, toasts, mockup controls (state/role).. Mockup never gates pages: deep links open signed in; `demoPanel` has signed in / signed out (also on front page), plus state and role on inner pages |
| `js/lib/html.js` | `html` tagged template with escaping, `raw`, `cls`. JSX-like semantics for 1:1 React port. |
| `js/lib/format.js` | Number/currency/token/duration formatters. |
| `js/lib/charts.js` | `chart` (uPlot, token-themed), `gauge`, `scatter`, `barList`; `mountCharts` after render. |
| `js/components/ui.js` | Reusable component functions (inventory in `ui-contract.md`). |
| `js/data/mock.js` | Fixtures: users (one `group` each), `groups` (tenants), `groupOf`, `groupUsers`, `groupAccounts`, accounts per plan type, events, catalog, updates, audit, routing, policy. |
| `js/data/models-snapshot.js` | Real models.dev snapshot (trimmed) used for model metadata. |
| `js/views/user.js` | `myCapacity`, `reserveOf` capacity helpers. |
| `js/views/welcome.js` | Front page `login` (signed-out card = spec for the Keycloak login theme, see design D14) (theme toggle `cycle-theme` top right, dark / light / contrast like the dashboard): brand panel (headline, description, app screenshot fitted to viewport, background `quotaBars` (animated owner/grant/group split bars, `.kc-bar` scaleX, off under prefers-reduced-motion) + `signInCard` (email/password form, show password, forgot, remember, GitHub/SSO, then OTP step; `submitLogin` mock validation; production = Keycloak themed login, D14) or, when signed in, `downloadCard` (`PLATFORMS`, `detectOS`, `dl-os`, `download`, `open-app`, metrics link, sign out). |
| `js/views/metrics.js` | Metrics tabs `overview`, `cost`, `performance`, `reliability`, `accountsView`, `people`; shared `head` (scope, range, full-metrics link); `scopeOf` clamps members to their group, `all` admin-only. |
| `js/views/accounts.js` | Account detail for admins (overview, sharing editor, guests, usage, settings tabs); `splitBar`. |
| `js/views/admin.js` | Admin console: overview, groups and users, all accounts, sharing and limits, model catalog, routing, gateway updates, audit log, system settings. |
| `vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT, incl. `brand-apple`, `brand-windows`, `terminal-2`), uPlot (MIT). |
