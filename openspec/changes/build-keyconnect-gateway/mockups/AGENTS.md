# mockups

Two approved UIs, same tokens and themes (design D12). `app/` is the small desktop app (Tauri) where everyone does the work: accounts, share requests, grants, endpoint + key. `web/` is the web frontend for everyone: Metrics (me / my group; admins all groups) plus the admin console for admins. Plain ES modules, no build; serve either folder statically. Live clients copy them 1:1 (see `ui-contract.md`).

| File | Purpose |
|---|---|
| `index.html` | Landing page linking both mockups. |
| `app/index.html` | Entry; loads `styles/tokens.css`, `styles/app.css`, `js/app.js`. |
| `app/styles/tokens.css` | Copy of approved tokens (themes `dark`, `light`, `contrast`; `--quota-owner/grant/public`). Only raw literals. |
| `app/styles/app.css` | Window shell, tabs, cards, controls, switch, quota bar + key, sheets, sign-in, mockup stage. Tokens only. |
| `app/js/app.js` | Single-window app (Settings shows base URL + API key, no tool setup): screens `signin`, `accounts`, `requests`, `settings`, `admin`; sheets `request`, `connect`; `split` bar with per-bar key; actions via `data-action`, sliders via `data-bind`; mockup bar (screen, role, data, theme, notification). |
| `app/js/data.js` | Fixtures: `me`, `users`, `providers`, `policy`, `accounts` (windows, split, share, myShare), `incoming`/`outgoing` requests, `tools`, `keycloakGroups`, `server`. |
| `app/js/html.js` | Escaping `html` tagged template (copied from `web/js/lib/html.js`). |
| `app/vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT). |
| `web/` | Web frontend: Metrics for everyone, admin console for admins (`renderBody` gates admin routes). Files listed in `web/AGENTS.md`. |
