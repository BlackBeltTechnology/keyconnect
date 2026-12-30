# Admin surfaces mock

Mockups for the change `group-admins-and-admin-plugin`. Plain ES modules on fixtures. They use the web client's own
tokens and components, copied from `server/web` (styles, `js/lib`, `js/components/ui.js`, with icon paths made
relative). Nothing is saved.

| File | What |
|---|---|
| `index.html` | Launcher |
| `plugin.html`, `js/plugin.js` | KeyConnect plugin for realm admins (design D16, D20): no top bar of its own (LiteLLM's); sidebar Setup (Groups: group list, New group, rename, delete, sharing limits, options the group admin may use, group admins, invite links with revoke, members; Models; Accounts and providers: one panel per provider with pause, quota or price per 1M tokens, "Add shared provider", gifts; the shared provider's drawer edits each group's weekly cap, task 8.2a, awaiting approval: even split by default with "Reset to even split", no cap below this week's spend, the Unsaved changes bar), People and access (People: "waiting for a group" callout and filter; drawer sets home group, ask-only groups, roles, suspend/restore with confirmed effects; Keys), Operations (Requests, Health, Audit log with outcome), Usage link. Accepts LiteLLM's claim only from its parent on the same origin. `js/plugin-admin.js`: Models, provider headers, shared provider form, People drawer, Requests, Health (one list of checks, issues first and open, safe diagnostics). `js/plugin-pages.js`: Keys, revoke, end gift. |
| `js/plugin-pages.js`, `js/plugin-data.js` | The eight pages beyond the core four and their fixtures; `pageActions` merged into `plugin.js`'s mount table. `REFUSAL_DEMOS` shows what LiteLLM's own Create key / Invite user / Access group buttons get from the gate. |
| `js/plugin-models.js`, `js/models-data.js` | Models page (design D28, mocked for the user's approval): one collapsible section per model maker (count, groups, routes), Search + Provider + Group filters with "Showing N of M models", sections closed past 30 models, dated snapshots folded under their alias; "Add short name" in the header (dialog), Models / Short names tabs and the prices status line above the list, short names on rows and in the drawer; model drawer (limits, prices, what it can do, dated versions, served by, connection settings, "Set by KeyConnect" with reasons); route view in the same drawer (timeouts, write-only extra headers on API-key routes, forbidden names refused). Fixture: 120 models from 6 makers, `o3-pro` with its own first-byte timeout, the DeepSeek route with `X-Egress-Token`; adds a Mistral account to `ACCOUNTS`. |
| `style.html`, `js/style.js`, `styles/system.css` | Live style guide and the shared patterns (ui-contract.md, design D31). Score: `score/score-admin.cjs`. |
| `js/plugin-shared.js` | "Add shared provider" (design D30, awaiting approval): provider picker (search, sign-ins, API keys, show all, Other), key form, terms warning and sign-in, sign in again for an expired shared account. |
| `js/plugin-admin.js` `tagSet` | Person drawer tag rows (user review, mocked for approval): "Can also ask in" and "Roles" share one component, a tag per value with a "Remove <value>" button (`minus` icon) and "+" ("Add group" / "Add role") opening a menu of what is left (arrow keys, Escape closes the menu before the drawer, 44px on phones). Realm admin replaces and hides group admin; the last realm admin is kept with "Appoint another realm admin first." in the drawer. |
| `js/plugin-boot.js` | Standalone redirect to the real LiteLLM; sizes the shell to the visible part of the frame (`--vis-h`, design D7 layout). |
| `group.html`, `js/group.js` | Web client "My group" for group admins (Ana, platform): Members, invitations ("Add person" = email invite with a personal join link), invite links (create with lifetime and uses, shown once, revoke), Group accounts (task 9.10, awaiting approval: list with status, limit, Managed by; Connect = API key, or a subscription login after the provider-terms warning with a device code or "paste the address"; Sign in again first, Rename, Pause, Disconnect, each saved on its own), Spare order with live preview, Sharing, Audit. "View as Tomás" shows the invitation card. |
| `join.html`, `js/join.js` | Public join page for an invite link (design D17): signed in (one click), signed out (sign in, come back), new person (signs up on the sign-in page and comes back; KeyConnect creates no account), invalid link (one generic message). `no-referrer`; token removed from the address bar. |
| `scope.html`, `js/scope.js`, `styles/scope.css` | Scope showcase: which LiteLLM AI Gateway pages the plugin takes over. Base (port KeyConnect-owned pages / port everything) plus add-ons (Usage page, edge write-block); every page of LiteLLM v1.109.1's sidebar classified by litellm-admin ownership; both sidebars, gains, costs; copyable decision line. |
| `styles/polish.css` | Mock-loop polish layer, loaded last on `plugin.html`, `group.html`, `join.html`. Type scale, quiet default states (`quiet()` in `ui.js`), red borderless row actions (`btn-ghost-danger`), stacked label/value table rows below 640px (`td[data-label]`), toolbar order, collapsed mock panel. Rules recorded in `ui-contract.md` Invariants. |
| `js/rank.js` | The mock gate and spare order (design D6/D9). The explainer and the group preview both call `explain()`. |
| `js/data.js` | One story: Johnny, Derek (on holiday), Ben, Bob on the spare tokens, Priya's gift. |
| `litellm/lan_proxy.py` | One origin for LAN access (port 4620, `--lan` binds 0.0.0.0): `/kc-plugin/*` -> 4610, rest -> LiteLLM 4611. Mock only. |
| `litellm/plugin_server.py` | Mock plugin backend. It serves the UI at `/kc-plugin/`, the start page at `/kc-plugin/start`, and verifies LiteLLM's claim with the derived key (design D8). |
| `js/order-editor.js` | Spare-order editor, group admin only (design D15/D16): "Try first" people (`owner` rank first) + strategy cards (Expiring tokens first / Most room left first / Custom builder) + live preview in the "Who answers?" wording, with skipped-person reasons. |
| `score/score-order.cjs` | Mock-loop scorer: axe-core WCAG-AA gate + rubric (cited heuristics) on the group admin's editor, the realm Groups page (no editor there) and the shared provider cap editor (drawer, one cap changed: cap above the bar, spend floor explained), 375/768/1440, light and dark; exit 1 on any failure. Run: `NODE_PATH=tests/e2e/node_modules node mockups/admin-surfaces/score/score-order.cjs <mock base url>`. |
| `js/kit.js`, `styles/mock.css` | Render kit and plugin styles. `render()`/`refreshOverlay()` set `--savebar-h` (Unsaved changes bar height) and keep focus and caret; while the bar shows, `.pl-body` and `.drawer-body` get scroll-padding of its height plus offset and gap, so it never hides the changed control or the last content. |
| `score/score-models.cjs` | Models page and person drawer scorer (D28, roles review): axe-core WCAG 2.2 AA gate + 18-item rubric (incl. same tag row for groups and roles, "Remove <value>" names, 44px on phones; (short names and prices above the fold, Hick's law, closed by default, count, labels, 24px targets, one primary, reflow, no em dashes, red Remove, capabilities in text, reasons for what is locked, no ids, no header value in the page, aria booleans) over 9 states x 375/768/1440 x light/dark. `NODE_PATH=tests/e2e/node_modules node mockups/admin-surfaces/score/score-models.cjs <base url>`. |
| `score/score-plugin.mjs` | Built-plugin scorer (task 8.4): the same axe-core WCAG 2.2 AA gate + a 13-item rubric (ui-contract Invariants: labels, 24px targets, one primary, reflow, no em dashes, red destructive actions, quiet defaults, stacked tables, width cap, no ids, no keys, aria booleans) on every page of the BUILT plugin (`server/web/dist/kc-plugin`) with the built-plugin L3 fake API, plus dialog and drawer states, 375/768/1440, light and dark; exit 1 on any failure. Run: `npm run build --prefix server/web && node mockups/admin-surfaces/score/score-plugin.mjs`. | Models states: open sections, short names, alias dialog, model drawer, model and route settings, subscription route (10.5).
| `STATIC.md` | Why these mocks are static HTML (frontend-mockup-loop exception b). |
| `start.html` | Admin-host front door (design D14): sets LiteLLM's workspace to KeyConnect when the browser has none saved, then opens `/ui/`. LiteLLM's `ROOT_REDIRECT_URL=/kc-plugin/start` sends `/` here. |
| `litellm/config.yaml` | LiteLLM config that registers the plugin (`general_settings.plugins`, url, no key). |

## Static preview

Serve this directory with any static server and open `index.html`. The realm-admin card opens the real LiteLLM admin
site (next section), and `plugin.html` opened on its own redirects there; `plugin.html?standalone` shows the bare page.
`group.html` (web client) needs only the static server.

## Inside the real LiteLLM admin site

LiteLLM's UI sign-in needs a database, so this uses a throwaway Postgres and the pinned upstream image from
`ops/litellm/Dockerfile`:

```bash
export LITELLM_SALT_KEY=sk-mock-salt-$(openssl rand -hex 8)
docker run -d --name kc-mock-litellm-pg -e POSTGRES_PASSWORD=mock -e POSTGRES_DB=litellm -p 127.0.0.1:55432:5432 postgres:16-alpine
uv run python mockups/admin-surfaces/litellm/plugin_server.py &        # http://localhost:4610/kc-plugin/
docker run -d --name kc-mock-litellm -p 127.0.0.1:4611:4000 \
  -e LITELLM_MASTER_KEY=sk-mock-master -e LITELLM_SALT_KEY="$LITELLM_SALT_KEY" \
  -e DATABASE_URL=postgresql://postgres:mock@host.docker.internal:55432/litellm \
  -e DOCS_URL=/docs -e ROOT_REDIRECT_URL=/kc-plugin/start \
  -v "$PWD/mockups/admin-surfaces/litellm/config.yaml:/app/config.yaml:ro" \
  ghcr.io/berriai/litellm@sha256:11175975a3093e05e92faee2fe2fe3412a3ae2fcaa849eb0fe25d5f0d8bcb2e9 --config /app/config.yaml --port 4000
```

Start `litellm/lan_proxy.py` (below), open `http://<plugin origin>/` and sign in as `admin` / `sk-mock-master`; the
first visit opens in the "KeyConnect" workspace (switch to AI Gateway at the top left; the browser remembers the last
choice). `/` redirects to `/kc-plugin/start`, which only the proxy's single origin serves. The plugin header shows "Signed in through LiteLLM as default_user_id · proxy_admin" once the claim
has been verified.

From another device on the LAN: `uv run python mockups/admin-surfaces/litellm/lan_proxy.py --lan` serves LiteLLM and
the plugin on one origin (port 4620). Set the plugin `url` in `litellm/config.yaml` to `http://<lan-ip>:4620/kc-plugin`,
restart `kc-mock-litellm`, and open `http://<lan-ip>:4620/ui/` (that exact address: LiteLLM hands its sign-in only to
the configured plugin origin).

