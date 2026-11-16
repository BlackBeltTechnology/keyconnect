# mockups

Two approved UIs, same tokens and themes. `app/` is the small native desktop app (Tauri) for every member. `web/` is the full web console for users with the Keycloak admin role (all user views plus the admin console); members who open it get a pointer to the desktop app. Plain ES modules, no build; serve either folder statically. The live apps copy screens, copy and components 1:1 (see `ui-contract.md`, design D12/D13).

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
| `web/` | Full admin web console: user views + admin console, admin-only (`renderBody` gates non-admins). Files listed in `web/AGENTS.md`. |
