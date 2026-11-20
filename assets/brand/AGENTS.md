# assets/brand

KeyConnect icon masters and the generator that writes every icon target. Edit an SVG, run `assets/brand/generate.sh`,
commit the SVG and the regenerated files together. Colours are the `.brand-mark` tokens (`tokens.css`): light
`--accent` hsl(28 85% 32%) = `#974d0c` with white, dark `--accent` hsl(32 78% 56%) = `#e69537` with `--accent-fg`
`#131316`; corner radius `--radius-md` on the 26 px mark (6/26 of the side). Checks: `tests/release/test_brand_icons.py`,
`server/web/src/__tests__/icons.test.ts`, `server/api/tests/unit/websec/test_websec_icons.py`.

| File | Purpose |
|---|---|
| `keyconnect-icon.svg` | Master: Tabler key, white, on the light-theme accent rounded square. Web favicon, PWA 192/512, Tauri app icons, colour tray icons, LiteLLM light logo, all `.ico` favicons. |
| `keyconnect-icon-dark.svg` | Dark-theme `.brand-mark` (dark key on amber): LiteLLM `logo-dark.png`. |
| `keyconnect-icon-maskable.svg` | Full-bleed square, key inside the 80 % safe zone: PWA maskable 192/512, `apple-touch-icon.png`. |
| `keyconnect-icon-mono.svg` | Black key on transparent: macOS tray template (`tray-template.png` / `@2x`). |
| `generate.sh` | Writes all targets: `server/web/public/{favicon.svg,favicon.ico,apple-touch-icon.png,icons/*}`, Keycloak `login/resources/img/favicon.ico`, `ops/brand/*`, `client/src-tauri/icons/*` (existing names only). Needs `npm ci --prefix client` (Tauri CLI `tauri icon` rasterises with resvg, writes ico/icns); preview (`/tmp/kc-icon-preview.png` or `$1`) needs the Playwright Chromium of `tests/e2e`. |
| `ico.mjs` | PNG-in-ICO packer (`favicon.ico` 16/32/48). |
| `preview.mjs` | Preview sheet: 16/32/128/512 on light and dark, maskable under a circle, tray template. |
| `LICENSES.md` | Tabler Icons MIT notice for the glyph. |
