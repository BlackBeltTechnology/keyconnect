# server/web

Web client (Vite, plain ES modules), ported 1:1 from `openspec/changes/build-keyconnect-gateway/mockups/web`
(design D13). Built assets are served by `keyconnect-api`. Tests: `npm test` (vitest, jsdom).

| File | Purpose |
|---|---|
| `index.html` | Entry HTML; loads `/js/theme-boot.js` (classic, before paint), tokens.css, base.css. |
| `package.json / package-lock.json` | Scripts `dev`, `build`, `test`; dev deps vite, vitest, jsdom. |
| `public/` | Copied 1:1 from mockups/web: `js/theme-boot.js`, `styles/tokens.css`, `styles/base.css`, `vendor/fonts/`. |
| `src/__tests__/` | L1 vitest. `smoke.test.ts` is the exemplar. |
| `src/main.js` | Entry module (renders the heading until the web-frontend group). |
| `vite.config.js` | Vite + vitest config (jsdom). |
