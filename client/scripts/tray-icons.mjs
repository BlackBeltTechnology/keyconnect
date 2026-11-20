// Tray icons from the KeyConnect key glyph (`i-key` in ui/vendor/icons.svg): macOS monochrome template images
// (16 px @1x, 32 px @2x; black + alpha, the menu bar tints them) and Windows / Linux colour icons (dark key on the
// accent tile, 16 / 24 / 32 px). Renders with the Playwright Chromium the e2e tests already use.
// Run from client/: node scripts/tray-icons.mjs
import { chromium } from "@playwright/test";
import { readFileSync } from "node:fs";

const sprite = readFileSync(new URL("../ui/vendor/icons.svg", import.meta.url), "utf8");
const key = sprite.match(/<symbol id="i-key"[^>]*>([\s\S]*?)<\/symbol>/)[1];
// Brand colours of tokens.css (dark theme): --accent and --accent-fg.
const ACCENT = "hsl(32 78% 56%)";
const ACCENT_FG = "hsl(240 6% 8%)";
const out = new URL("../src-tauri/icons/", import.meta.url).pathname;

const glyph = (stroke, width) =>
  `<g fill="none" stroke="${stroke}" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round">${key}</g>`;
const template = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">${glyph("#000", 2)}</svg>`;
const colour = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect width="24" height="24" rx="5" fill="${ACCENT}"/>`
  + `<g transform="translate(3.6 3.6) scale(0.7)">${glyph(ACCENT_FG, 2.4)}</g></svg>`;

const files = [
  ["tray-template.png", template, 16],
  ["tray-template@2x.png", template, 32],
  ["tray-16.png", colour, 16],
  ["tray-24.png", colour, 24],
  ["tray-32.png", colour, 32],
];

const browser = await chromium.launch();
for (const [name, svg, size] of files) {
  const page = await browser.newPage({ viewport: { width: size, height: size }, deviceScaleFactor: 1 });
  await page.setContent(`<style>html,body{margin:0;background:transparent}svg{display:block;width:${size}px;height:${size}px}</style>${svg}`);
  await page.screenshot({ path: out + name, omitBackground: true });
  await page.close();
  console.log(name, size);
}
await browser.close();
