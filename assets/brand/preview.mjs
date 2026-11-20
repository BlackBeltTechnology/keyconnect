// Preview sheet: the icon at 16/32/128/512 px on the light and dark page backgrounds (tokens.css --bg), plus the
// maskable icon under a circle mask and the monochrome tray template. Renders with the Playwright Chromium the
// e2e tests already use. Usage: node preview.mjs <png dir> <out.png>
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(new URL("../../tests/e2e/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const [dir, out] = process.argv.slice(2);
const uri = (f) => `data:image/png;base64,${readFileSync(`${dir}/${f}`).toString("base64")}`;
const row = (bg, mono) => `<div class="row" style="background:${bg}">
  ${[16, 32, 128, 512].map((s) => `<img src="${uri(`icon-${s}.png`)}" width="${s}" height="${s}">`).join("")}
  <img class="mask" src="${uri("maskable-512.png")}" width="128" height="128">
  <img src="${uri("mono-32.png")}" width="32" height="32" style="${mono}">
</div>`;
const html = `<style>body{margin:0}.row{display:flex;align-items:center;gap:32px;padding:32px}.mask{border-radius:50%}</style>
${row("#f7f7f8", "")}${row("#111113", "filter:invert(1)")}`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1100, height: 400 } });
await page.setContent(html);
await page.screenshot({ path: out, fullPage: true });
await browser.close();
console.log(out);
