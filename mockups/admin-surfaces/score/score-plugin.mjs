// Built-plugin scorer (frontend-mockup-loop step 4 on the shipped pages, task 8.4): axe-core WCAG 2.2 AA gate +
// boolean rubric (cited rules, ui-contract.md Invariants), score in code. It drives the BUILT plugin
// (server/web/dist/kc-plugin) with the fake plugin API of the built-plugin L3 (tests/e2e/plugin-fake.ts): every page,
// plus the states with a dialog or drawer open. Widths 375 / 768 / 1440, light and dark. Exit 1 while a gate or
// rubric item fails.
// Usage: npm run build --prefix server/web && node mockups/admin-surfaces/score/score-plugin.mjs [outDir]
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fakePlugin, openPlugin, story } from "../../../tests/e2e/plugin-fake.ts";

const require = createRequire(new URL("../../../tests/e2e/package.json", import.meta.url));
const { chromium } = require("playwright");
const AXE = require.resolve("axe-core/axe.min.js");
const OUT = process.argv[2] || join(tmpdir(), "kc-plugin-score");
mkdirSync(OUT, { recursive: true });

const click = (sel) => async (p) => { await p.locator(sel).first().click(); await p.waitForTimeout(350); };
const fill = (sel, text) => async (p) => { await p.locator(sel).fill(text); await p.waitForTimeout(150); };
const seq = (...steps) => async (p) => { for (const s of steps) await s(p); };
const expand = click('button:has-text("Expand all")');

// [id, page tab, open the state, story options]
const STATES = [
  ["groups", "groups"],
  ["groups-spare-confirm", "groups", seq(click("#r-spareMovable"), click('button:has-text("Save")'))],
  ["models", "models"],
  ["models-open", "models", click('[data-action="mAll"][data-open="1"]')],
  ["models-short-names", "models", click('[role="tab"][data-value="short"]')],
  ["models-alias-dialog", "models", click('.page-head [data-action="aliasOpen"]')],
  ["models-drawer", "models", seq(fill("#m-q", "o3-pro"), click('[data-action="modelOpen"][data-id="openai/o3-pro"]'))],
  ["models-model-settings", "models", seq(fill("#m-q", "o3-pro"), click('[data-action="modelOpen"][data-id="openai/o3-pro"]'), click('[data-action="modelEdit"]'))],
  ["models-route-settings", "models", seq(fill("#m-q", "deepseek-chat"), click('[data-action="modelOpen"][data-id="deepseek/deepseek-chat"]'), click('[data-action="routeOpen"]'))],
  ["models-route-subscription", "models", seq(fill("#m-q", "sonnet-4-5"), click('[data-action="modelOpen"][data-id="anthropic/claude-sonnet-4-5"]'), click('[data-action="routeOpen"][data-route="claude"]'))],
  ["pool", "pool", expand],
  ["pool-shared-drawer", "pool", seq(expand, click('[data-action="poolDetail"][data-id="a-shared-deepseek"]'))],
  ["pool-add-shared", "pool", click('[data-action="sharedAdd"]')],
  ["people", "people"],
  ["people-drawer", "people", click('[data-action="personOpen"][data-id="u-ana"]')],
  ["people-add", "people", click('[data-action="addOpen"]')],
  ["keys", "keys"],
  ["requests", "requests"],
  ["health", "health"],
  ["audit", "audit"],
  ["first-run", "groups", null, { empty: true }],
];

// Each check: [id, rule cited, (page) => true | reason]. Inside an open dialog or drawer only that layer counts.
const LAYER = () => document.querySelector(".modal, [role=dialog], .drawer") || document.getElementById("main") || document.body;
const CHECKS = [
  ["one-h1", "H4 consistency: one page title", (p) =>
    p.evaluate(() => document.querySelectorAll("h1").length === 1 || `${document.querySelectorAll("h1").length} h1`)],
  ["labels", "ui-contract: label above every field, never placeholder-as-label (NN/g forms)", (p) =>
    p.evaluate(() => { const bad = [...document.querySelectorAll("input:not([type=hidden]), select, textarea")].filter((e) => e.offsetParent && !(e.getAttribute("aria-label") || (e.id && document.querySelector(`label[for="${e.id}"]`)) || e.closest("label"))); return bad.length === 0 || `${bad.length} unlabeled: ${bad.map((e) => e.id || e.name).slice(0, 3)}`; })],
  ["targets", "WCAG 2.5.8 target size: >= 24x24 (a control inside its label counts the label)", (p) =>
    p.evaluate(() => { const bad = [...document.querySelectorAll("button:not([disabled]), select, a[href], input[type=checkbox], input[type=radio]")].filter((e) => { const r = (e.closest("label") || e).getBoundingClientRect(); const inline = e.tagName === "A" && getComputedStyle(e).display === "inline"; return r.width && !inline && (r.width < 24 || r.height < 24); }); return bad.length === 0 || `${bad.length} under 24px: ${bad.slice(0, 3).map((e) => (e.textContent || e.id || e.className).trim().slice(0, 24))}`; })],
  ["one-primary", "ui-contract: one primary action per view or dialog (Von Restorff)", (p) =>
    p.evaluate((layer) => { const root = eval(layer)(); const n = [...root.querySelectorAll(".btn-primary")].filter((b) => b.offsetParent).length; return n <= 1 || `${n} primary buttons`; }, `(${LAYER})`)],
  ["no-overflow", "WCAG 1.4.10 reflow: no horizontal scroll", (p) =>
    p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 || `page is ${document.documentElement.scrollWidth}px in ${innerWidth}px`)],
  ["no-em-dash", "ui-contract: no em dashes in visible text", (p) =>
    p.evaluate(() => !document.body.innerText.includes("\u2014") || "em dash in visible text")],
  ["danger-red", "ui-contract: destructive actions are red (--danger)", (p) =>
    p.evaluate(() => { const probe = document.createElement("span"); probe.style.color = "var(--danger)"; document.body.append(probe); const red = getComputedStyle(probe).color; probe.remove();
      const bad = [...document.querySelectorAll("button")].filter((b) => b.offsetParent && /^(Delete|Revoke|Suspend|Remove|End gift|Pause \w+ for everyone)/.test(b.textContent.trim()) && getComputedStyle(b).color !== red && getComputedStyle(b).backgroundColor !== red);
      return bad.length === 0 || `not red: ${bad.slice(0, 3).map((b) => b.textContent.trim())}`; })],
  ["quiet-defaults", "ui-contract: default states are quiet text, badges mark exceptions only", (p) =>
    p.evaluate(() => { const bad = [...document.querySelectorAll(".badge")].filter((b) => b.offsetParent && /^(Active|Healthy|Member)$/.test(b.textContent.trim())); return bad.length === 0 || `${bad.length} default-state badges`; })],
  ["tables-stack", "ui-contract: below 640px tables restack into label/value rows", (p) =>
    p.evaluate(() => { if (innerWidth >= 640) return true; const bad = [...document.querySelectorAll("table")].filter((t) => t.offsetParent && t.scrollWidth > t.clientWidth + 1); return bad.length === 0 || `${bad.length} tables scroll sideways`; })],
  ["width-cap", "ui-contract: data pages cap at 1120px, settings at 760px", (p) =>
    p.evaluate(() => { const m = document.querySelector(".page, #main > *"); if (!m || innerWidth < 1300) return true; return m.getBoundingClientRect().width <= 1121 || `content ${Math.round(m.getBoundingClientRect().width)}px wide`; })],
  ["no-ids", "admin-plugin \"ids never shown\": no internal ids in visible text", (p) =>
    p.evaluate(() => { const hit = document.body.innerText.match(/\b(u|g|a|k|il)-[a-z][a-z0-9-]+\b|kc-acct-|[0-9a-f]{8}-[0-9a-f]{4}-/g); return !hit || `ids shown: ${[...new Set(hit)].slice(0, 3)}`; })],
  ["no-secret", "subscription-accounts \"Shared provider keys stay secret\": only the last 4 characters", (p) =>
    p.evaluate(() => !/\bsk-[A-Za-z0-9-]{6,}/.test(document.body.innerText) || "a key is visible")],
  ["aria-booleans", "WAI-ARIA: state attributes are true or false", (p) =>
    p.evaluate(() => { const bad = [...document.querySelectorAll("[aria-expanded], [aria-selected], [aria-pressed], [aria-checked]")].filter((e) => ["aria-expanded", "aria-selected", "aria-pressed", "aria-checked"].some((a) => e.hasAttribute(a) && !["true", "false", "mixed"].includes(e.getAttribute(a)))); return bad.length === 0 || `${bad.length} empty aria booleans`; })],
];

const b = await chromium.launch();
const rows = []; let gateFail = 0;
for (const [id, tab, open, opts] of STATES) for (const theme of ["light", "dark"]) for (const w of [375, 768, 1440]) {
  const p = await b.newPage({ viewport: { width: w, height: 1000 }, colorScheme: theme });
  const errs = []; p.on("pageerror", (e) => errs.push(e.message));
  await fakePlugin(p, story(opts || {}));
  await openPlugin(p, tab); await p.waitForTimeout(500);
  if (open) { try { await open(p); } catch (e) { errs.push(`open: ${e.message.split("\n")[0]}`); } }
  await p.addScriptTag({ path: AXE });
  const axe = await p.evaluate(async () => (await window.axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] } })).violations.map((v) => `${v.id} (${v.nodes.length})`));
  if (axe.length || errs.length) gateFail++;
  const res = [];
  for (const [cid, rule, fn] of CHECKS) { let r; try { r = await fn(p); } catch (e) { r = `error: ${e.message}`; } res.push({ id: cid, rule, ok: r === true, why: r === true ? "" : r }); }
  await p.screenshot({ path: join(OUT, `${id}-${theme}-${w}.png`), fullPage: true });
  rows.push({ s: id, theme, w, axe, res, errs }); await p.close();
}
await b.close();
let pass = 0, n = 0; const fails = {};
for (const r of rows) for (const c of r.res) { n++; if (c.ok) pass++; else (fails[c.id] ||= { rule: c.rule, where: [] }).where.push(`${r.s}/${r.theme}/${r.w}: ${c.why}`); }
console.log(`GATE (axe WCAG 2.2 AA, no page errors): ${gateFail ? "FAIL" : "pass"}`);
for (const r of rows) if (r.axe.length || r.errs.length) console.log(`  ${r.s}/${r.theme}/${r.w}: axe ${r.axe.join(", ") || "-"} ${r.errs.length ? "| " + r.errs[0] : ""}`);
console.log(`RUBRIC: ${pass}/${n} = ${(pass / n).toFixed(3)} (${STATES.length} states x 6 viewports x ${CHECKS.length} checks)`);
for (const [cid, f] of Object.entries(fails)) console.log(`  FAIL ${cid} [${f.rule}]\n    ${[...new Set(f.where)].slice(0, 6).join("\n    ")}`);
console.log(`screens: ${OUT}`);
process.exit(gateFail || pass < n ? 1 : 0);
