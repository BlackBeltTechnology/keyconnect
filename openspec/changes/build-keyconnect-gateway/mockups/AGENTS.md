# mockups

Two approved UIs, same tokens and themes (design D12). `app/` is the background tray app (Tauri): popover with quick actions (accounts, share requests, grants), notifications, rerunnable setup wizard; no keys or tool setup. `web/` is the web frontend for everyone: Metrics (me / my group; admins all groups) plus the admin console for admins. Plain ES modules, no build; serve either folder statically. Live clients copy them 1:1 (see `ui-contract.md`).

| File | Purpose |
|---|---|
| `index.html` | Landing page linking both mockups. |
| `app/index.html` | Entry; loads `styles/tokens.css`, `styles/app.css`, `js/app.js`. |
| `app/styles/tokens.css` | Copy of approved tokens (themes `dark`, `light`, `contrast`; `--quota-owner/grant/public`). Only raw literals. |
| `app/styles/app.css` | Menu bar + tray icon, popover, tray menu, setup steps, window shell, tabs, cards, controls, switch, quota bar + key, sheets, sign-in, mockup stage. Tokens only. |
| `app/js/app.js` | Tray app, plain-language sharing (D8): Accounts (own: "Don't let others go over" `limit` slider, "Give away what I won't use" `spare`, gifts with Stop; "People give you"; `chainCard` "Your queue" (own accounts then gifts in approval order, up/down, group's spare tokens fixed last; `sim-yes` appends a new gift + `yesNote`, `sim-end` removes an ended gift; `a_try` mockup buttons); "Ask {name}"), Asks ("Yes, give N%" / "No thanks", You asked), ask sheet, `settings`, `admin` (max limit, biggest gift); `setup` wizard; `trayMenu`; `osNote` with Yes / Open / Later; mockup bar. |
| `app/js/data.js` | Fixtures: `me`, `users`, `providers`, `policy` (`maxLimit`, `maxGift`, `askExpiryDays`), `accounts` (windows, split, `share` {open, limit, spare, gives}, myShare), `chain`, `incoming`/`outgoing` asks, `server`. |
| `app/js/html.js` | Escaping `html` tagged template (copied from `web/js/lib/html.js`). |
| `app/vendor/` | Geist fonts (OFL), Tabler icon sprite (MIT). |
| `sharing/index.html` | Interactive explainer (not a product screen): one-window simulator, policy cards, rolling grants + fallback chain, routing comparison, recommendation. Loads `../app/styles/tokens.css`. |
| `sharing/sharing.css` | Explainer layout, chart, gate strip, routing grid. Tokens only. |
| `sharing/sharing.js` | `simulate()` one window (`N` steps): policies `static`, `ceiling` (taper), `surplus` (forecast usual/busy/max pace × time left × margin), `both` = max; `PRESETS`; `grants()` rolling grants (reserved vs best effort, inside ceiling, surplus near reset) + fallback chain own → grants → pool; `route()` round robin vs sticky (pinned-load-aware headroom), cache cost model. |
| `web/` | Web frontend: Metrics and API access for everyone; no admin pages. Admins get a sidebar link to the gateway console (design D17). Files listed in `web/AGENTS.md`. |
