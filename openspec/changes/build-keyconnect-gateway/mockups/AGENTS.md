# mockups

Two approved UIs, same tokens and themes (design D12). `app/` is the background tray app (Tauri): popover with quick actions (accounts, share requests, grants), notifications, rerunnable setup wizard; no keys or tool setup. `web/` is the web frontend for everyone: Metrics (me / my group; admins all groups) plus the admin console for admins. Plain ES modules, no build; serve either folder statically. Live clients copy them 1:1 (see `ui-contract.md`).

| File | Purpose |
|---|---|
| `index.html` | Landing page linking both mockups. |
| `app/index.html` | Entry; loads `styles/tokens.css`, `styles/app.css`, `js/app.js`. |
| `app/styles/tokens.css` | Copy of approved tokens (themes `dark`, `light`, `contrast`; `--quota-owner/grant/public`). Only raw literals. |
| `app/styles/app.css` | Menu bar + tray icon, popover, tray menu, setup steps, window shell, tabs, cards, controls, switch, quota bar + key, sheets, sign-in, mockup stage. Tokens only. |
| `app/js/app.js` | Tray app: popover screens `accounts`, `requests`, `settings` (API access link, Run setup again), `admin`; `setup` wizard (`STEPS` server, sign in, notifications, background; rerun from Settings); `trayMenu` quick actions; `osNote` notification with Grant / Review; sheets `request`, `connect`; mockup bar (screen, role, data, theme, tray menu, notification). |
| `app/js/data.js` | Fixtures: `me`, `users`, `providers`, `policy`, `accounts` (windows, split, share, myShare), `incoming`/`outgoing` requests, `tools`, `keycloakGroups`, `server`. |
| `app/js/html.js` | Escaping `html` tagged template (copied from `web/js/lib/html.js`). |
| `app/vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT). |
| `sharing/index.html` | Interactive explainer (not a product screen): one-window simulator, policy cards, rolling grants + fallback chain, routing comparison, recommendation. Loads `../app/styles/tokens.css`. |
| `sharing/sharing.css` | Explainer layout, chart, gate strip, routing grid. Tokens only. |
| `sharing/sharing.js` | `simulate()` one window (`N` steps): policies `static`, `ceiling` (taper), `surplus` (forecast usual/busy/max pace × time left × margin), `both` = max; `PRESETS`; `grants()` rolling grants (reserved vs best effort, inside ceiling, surplus near reset) + fallback chain own → grants → pool; `route()` round robin vs sticky (pinned-load-aware headroom), cache cost model. |
| `web/` | Web frontend: Metrics for everyone, admin console for admins (`renderBody` gates admin routes). Files listed in `web/AGENTS.md`. |
