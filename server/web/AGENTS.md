# server/web

Web client (Vite, plain ES modules), ported 1:1 from `openspec/changes/build-keyconnect-gateway/mockups/web`
(design D13) with real history paths (`/metrics…`, `/api-access`, `/download`) and the mockup's inline styles moved
to classes (CSP `style-src 'self'`; dynamic widths/colours go through `lib/dom.js`). Built assets (`dist/`, entry
`/js/app.js`) are served by `keyconnect-api`. All data comes from `/api/web/*` through `src/api/client.js`.
Tests: `npm test` (vitest, jsdom) against the mock API in `src/api/mock.js`.

| File | Purpose |
|---|---|
| `index.html` | Entry HTML; `/js/theme-boot.js` (classic, before paint), tokens, base, components, app and uPlot CSS; `#app`, `#overlay-root`, `#toast-root`. No inline script or style. Icon links (`favicon.ico`, `favicon.svg`, `apple-touch-icon.png`), `manifest.webmanifest`, `theme-color` per light/dark (`--bg`). |
| `public/favicon.svg, favicon.ico, apple-touch-icon.png, icons/` | Brand icons written by `assets/brand/generate.sh` (PWA 192/512 + maskable 192/512). |
| `public/manifest.webmanifest` | PWA manifest: name, `start_url` `/metrics`, dark `--bg` colours, icons incl. maskable. |
| `package.json / package-lock.json` | Scripts `dev`, `build`, `test`; dev deps vite, vitest, jsdom. |
| `vite.config.js` | Build names the entry `js/app.js` (root-absolute assets); vitest jsdom + `src/__tests__/setup.ts`. |
| `public/js/theme-boot.js` | Copied 1:1: applies saved `kc-theme-pref` or the system theme before first paint. |
| `public/styles/tokens.css, base.css, components.css` | Copied 1:1 from the mockup. Only `tokens.css` has raw literals. |
| `public/styles/app.css` | Classes replacing the mockup's inline styles (`pt-4`, `text-sm`, `gap-2`, `w-group`, `btn-tall`, `modal[data-wide]`, ...) and the Outside KeyConnect segment colour (`--border-strong`, a quiet neutral; the mockup does not draw Outside). |
| `public/vendor/` | Geist fonts (OFL), `icons.svg` Tabler sprite (MIT, referenced as `/vendor/icons.svg#i-<name>`), `uplot/uPlot.min.css`. |
| `src/main.js` | Entry module: `boot()`. |
| `src/app.js` | History router (`routes()`, `REDIRECTS` `/`→`/metrics`, `/api`→`/api-access`, "Page not found"), `state`, `load()` (me + page data per navigation, aborts and drops late answers), shell/sidebar (open asks badge from `me.open_asks`), theme button, toasts (`toast()` redraws only `#toast-root`, never the page), `copy` action (clipboard, then only that button gets `data-copied` + aria-label/title "Copied" for 1.5 s; refused -> "Could not copy"; no re-render), overlays (a backdrop click with `detail > 1` keeps the dialog open) (`openOverlay(fn, onClose)`), signed-in devices dialog (label + last use + Revoke), "Add a passkey" link (`/api/web/auth/passkey?return_to=<page>`), sign out (`POST /api/web/auth/logout` → `end_session_url`), event delegation (`data-action`, `data-form`, page links). |
| `src/api/client.js` | `request()` (CSRF header on changes, 401 → `signIn()` to `/api/web/auth/login?return_to=`, once per page load via `browser.leaving`), `ApiError` (`status`, `code`), `api.*` per `/api/web/*` route, `browser.go` (navigation seam for tests). |
| `src/api/mock.js` | `createMock(overrides)` stateful fake of every `/api/web/*` route (shapes from `server/api/openapi.json`; keys: 409 for a listed name, `createKey` override, revoke removes the key, GET still serves the revoked fixture like an older server), fixtures `ME`, `DOWNLOADS`, `INSIGHT`; `installFetchMock()` for vitest. Also used by Playwright route interception. |
| `src/components/ui.js` | Mockup components (icon, button, badge, status, panel, statPanel, quotaBar (zero segments not drawn, so the fill starts flush with the track), quotaKey (zero items dropped), table, segmented, field, input, select, alert, asksNote, emptyState, errorState, skeletonPanels, kv, copyable, `copyButton` (both states stacked in `.copy-swap`, CSS flips on `data-copied`: no layout shift), pageHead, modal, ...). |
| `src/lib/html.js, format.js` | Copied 1:1: escaping `html` template; number/currency/token formatters. |
| `src/lib/charts.js` | The one chart style of every metrics tab: `chart(spec)` (uPlot defaults themed by tokens, one unit per axis via `spec.unit`/`series.unit` (2nd unit = right axis), `axisFormat` (ms axis switches to s as a whole), `valueFormat`, `timeTick` (locale "15:00"/"Nov 20"), isolated values drawn as points (`isolatedPoints`), stacked bands, "Not enough data yet" without values, legend below, escaped tooltip), `chartOptions` (pure), `pendingCharts`, `barList`, `mountCharts`/`destroyCharts`. Tests `__tests__/charts.test.ts`. |
| `src/lib/dom.js` | `applyStyles(root)`: `data-w`, `data-left`, `data-bg` → CSSOM after render. |
| `src/vendor/uplot/uPlot.esm.js` | uPlot (MIT), bundled. |
| `src/views/metrics.js` | Six tabs over `/api/web/kpi/*`: shared header (scope Me / My group / All groups + Group filter from `me.groups`, range, Refresh), loading/empty/error, "You have no group", "Your account needs exactly one group", Performance with model insight and room, People rows for every member (muted "No requests in this range", "Not signed in yet" badge, "No one in this group yet" only without members). |
| `src/views/accounts.js` | `splitWindow` (owner, Gifts, Group, Outside KeyConnect; scales over-attribution to the provider total) and `splitBar`. |
| `src/views/api.js` | API access: endpoint copy, chat completions families, keys (revoked never listed; New key dialog: in-flight guard, "Creating…" disabled button, 409 inline "You already have a key with this name.", secret once; Revoke asks in a confirm dialog, then removes the row), `toolSnippets(server)`, `serverOf(access)`. |
| `src/views/download.js` | Desktop app: `detectOS`, default installer per OS, ARM64/Linux links, unsupported-device note, all installers (signed URLs), Connect panel, Updates line, `verifyCommands`, Open in app (`keyconnect://open?server=`). |
| `src/__tests__/` | L1 vitest: `setup.ts` (matchMedia/rAF stubs), `harness.ts` (`open(path, overrides)`), `smoke.test.ts` (exemplar + E416, E428), `shell.test.ts`, `pages.test.ts`, `metrics.test.ts`, `icons.test.ts` (icon/manifest links and files). |
