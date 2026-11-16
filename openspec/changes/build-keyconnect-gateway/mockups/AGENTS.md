# mockups

`app/` is the approved UI: the small native desktop app (Tauri target). Plain ES modules, no build; serve `app/` statically. The live app copies its screens, copy and components 1:1 (see `ui-contract.md`, design D12/D13). `web/` is the earlier full web frontend, superseded, kept as reference only.

| File | Purpose |
|---|---|
| `app/index.html` | Entry; loads `styles/tokens.css`, `styles/app.css`, `js/app.js`. |
| `app/styles/tokens.css` | Copy of approved tokens (themes `dark`, `light`, `contrast`; `--quota-owner/grant/public`). Only raw literals. |
| `app/styles/app.css` | Window shell, tabs, cards, controls, switch, quota bar + key, sheets, sign-in, mockup stage. Tokens only. |
| `app/js/app.js` | Single-window app: screens `signin`, `accounts`, `requests`, `settings`, `admin`; sheets `request`, `connect`; `split` bar with per-bar key; actions via `data-action`, sliders via `data-bind`; mockup bar (screen, role, data, theme, notification). |
| `app/js/data.js` | Fixtures: `me`, `users`, `providers`, `policy`, `accounts` (windows, split, share, myShare), `incoming`/`outgoing` requests, `tools`, `keycloakGroups`, `server`. |
| `app/js/html.js` | Escaping `html` tagged template (copied from `web/js/lib/html.js`). |
| `app/vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT). |
| `web/` | Superseded full web frontend mockup (user views + admin console). Reference only; do not port. |
