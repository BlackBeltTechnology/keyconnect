// Models page and person drawer scorer (design D28 + the roles review, frontend-mockup-loop step 4): axe-core WCAG 2.2 AA
// gate + boolean rubric with cited rules, score computed in code. States: the page with 120 models (collapsed, searched,
// expanded), the short names tab and dialog, the model drawer (data, timeout edit with an error), a route with
// write-only headers, a subscription route, and the person drawer's tag rows (roles menu open, last realm admin).
// Widths 375 / 768 / 1440, light and dark. Exit 1 while a gate or rubric item fails.
// Usage: NODE_PATH=tests/e2e/node_modules node mockups/admin-surfaces/score/score-models.cjs <mock base url> [outDir]
const { chromium } = require("@playwright/test");
const fs = require("fs");
const AXE = require.resolve("axe-core/axe.min.js");

const BASE = (process.argv[2] || "http://127.0.0.1:5198/").replace(/\/?$/, "/");
const OUT = process.argv[3] || "/tmp/kc-models-score";
fs.mkdirSync(OUT, { recursive: true });

const click = (sel) => async (p) => { await p.locator(sel).first().click(); await p.waitForTimeout(350); };
const fill = (sel, v) => async (p) => { await p.locator(sel).fill(v); await p.waitForTimeout(150); };
const seq = (...s) => async (p) => { for (const f of s) await f(p); };
const openModel = (q, id) => seq(fill("#m-q", q), click(`[data-action="modelOpen"][data-id="${id}"]`));

const person = (id) => click(`[data-action="personOpen"][data-id="${id}"]`);
// [id, open the state, page-level (fold checks apply), page tab]
const STATES = [
  ["models", null, true],
  ["search", fill("#m-q", "haiku"), true],
  ["expanded", click('[data-action="mAll"][data-open="1"]'), false],
  ["short-tab", click('[role="tab"][data-value="short"]'), true],
  ["alias-dialog", click('.page-head [data-action="aliasOpen"]')],
  ["drawer", openModel("sonnet-4-5", "anthropic/claude-sonnet-4-5")],
  ["drawer-edit", seq(openModel("o3-pro", "openai/o3-pro"), click('[data-action="modelEdit"]'), fill("#st-stream", "700"))],
  ["route-api", seq(openModel("deepseek-chat", "deepseek/deepseek-chat"), click('[data-action="routeOpen"]'))],
  ["route-sub", seq(openModel("sonnet-4-5", "anthropic/claude-sonnet-4-5"), click('[data-action="routeOpen"][data-route="anthropic"]'))],
  ["person-roles", seq(person("u-ana"), click('[data-action="pdMenu"][data-menu="role"]')), false, "people"],
  ["person-last-admin", seq(person("u-ben"), click('[data-action="pdRoleRm"]')), false, "people"],
];
const HEIGHT = { 375: 812, 768: 1024, 1440: 900 };

const LAYER = () => document.querySelector(".modal, .drawer") || document.getElementById("main") || document.body;
const CHECKS = [
  ["fold", "H1 visibility of system status + scroll depth (nngroup.com/articles/scrolling-and-attention): short names and prices above the fold", (p, page) => !page ||
    p.evaluate(() => { const bad = ['.page-head [data-action="aliasOpen"]', '[role="tab"][data-value="short"]', "[data-kc-prices]"].filter((s) => { const e = document.querySelector(s); return !e || e.getBoundingClientRect().bottom > innerHeight; }); return bad.length === 0 || `below the fold: ${bad}`; })],
  ["hick", "Hick's law (lawsofux.com/hicks-law): at most 7 sections to choose from", (p) =>
    p.evaluate(() => document.querySelectorAll('[data-action="mToggle"]').length <= 7 || "more than 7 sections")],
  ["disclosure", "Progressive disclosure (nngroup.com/articles/progressive-disclosure): sections closed by default past 30 models", (p, page, id) => id !== "models" ||
    p.evaluate(() => [...document.querySelectorAll('[data-action="mToggle"]')].every((t) => t.getAttribute("aria-expanded") === "false") || "a section starts open")],
  ["count", "H1 visibility of system status: the list says how many it shows", (p) =>
    p.evaluate(() => !document.querySelector(".models-stack") || /Showing \d+ of \d+ models/.test(document.querySelector("[data-kc-count]")?.textContent || "") || "no count")],
  ["labels", "ui-contract: label above every field, never placeholder-as-label (NN/g forms)", (p) =>
    p.evaluate(() => { const bad = [...document.querySelectorAll("input:not([type=hidden]), select, textarea")].filter((e) => e.offsetParent && !(e.getAttribute("aria-label") || (e.id && document.querySelector(`label[for="${e.id}"]`)) || e.closest("label"))); return bad.length === 0 || `${bad.length} unlabeled`; })],
  ["targets", "WCAG 2.5.8 target size: >= 24x24", (p) =>
    p.evaluate(() => { const bad = [...document.querySelectorAll("button:not([disabled]), select, a[href], summary")].filter((e) => { const r = e.getBoundingClientRect(); const inline = e.tagName === "A" && getComputedStyle(e).display === "inline"; return r.width && !inline && (r.width < 24 || r.height < 24); }); return bad.length === 0 || `${bad.length} under 24px: ${bad.slice(0, 3).map((e) => e.textContent.trim().slice(0, 20))}`; })],
  ["one-primary", "ui-contract: one primary action per view or dialog (Von Restorff)", (p) =>
    p.evaluate((layer) => { const root = eval(layer)(); const n = [...root.querySelectorAll(".btn-primary")].filter((b) => b.offsetParent).length; return n <= 1 || `${n} primary buttons`; }, `(${LAYER})`)],
  ["no-overflow", "WCAG 1.4.10 reflow: no horizontal scroll", (p) =>
    p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 || `page is ${document.documentElement.scrollWidth}px in ${innerWidth}px`)],
  ["no-em-dash", "ui-contract: no em dashes in visible text", (p) => p.evaluate(() => !/[\u2014\u2013]/.test(document.body.innerText) || "em or en dash")],
  ["danger-red", "ui-contract: destructive actions are red (--danger)", (p) =>
    p.evaluate(() => { const probe = document.createElement("span"); probe.style.color = "var(--danger)"; document.body.append(probe); const red = getComputedStyle(probe).color; probe.remove();
      const bad = [...document.querySelectorAll("button")].filter((b) => b.offsetParent && /^Remove/.test(b.textContent.trim()) && getComputedStyle(b).color !== red); return bad.length === 0 || `not red: ${bad.length}`; })],
  ["not-colour-only", "WCAG 1.4.1 use of colour: capabilities say Yes or No in text", (p) =>
    p.evaluate(() => [...document.querySelectorAll(".cando")].every((c) => /^(Yes|No)$/.test(c.textContent.trim())) || "a capability without text")],
  ["why-locked", "H10 help and documentation: what is not editable says why", (p) =>
    p.evaluate(() => { const d = document.querySelector(".not-editable"); return !d || d.querySelectorAll("dd").length >= 5 || "missing reasons"; })],
  ["no-ids", "admin-plugin \"ids never shown\": no internal ids", (p) =>
    p.evaluate(() => { const hit = document.body.innerText.match(/\b(u|g|a|k|il)-[a-z][a-z0-9-]+\b|kc-acct-|[0-9a-f]{8}-[0-9a-f]{4}-/g); return !hit || `ids: ${[...new Set(hit)].slice(0, 3)}`; })],
  ["no-secret", "admin-plugin \"Extra headers are write-only and checked\": no header value in the page", (p) =>
    p.evaluate(() => !/\bsk-[A-Za-z0-9-]{6,}/.test(document.documentElement.outerHTML) && [...document.querySelectorAll('input[type="password"]')].every((i) => !i.value) || "a secret is in the page")],
  ["tag-rows", "H4 consistency: \"Can also ask in\" and \"Roles\" are the same tag row, no role checkboxes", (p) =>
    p.evaluate(() => { const r = document.querySelector(".drawer .pd-rows"); return !r || (r.querySelectorAll(".tagset").length === 2 && !r.querySelector('input[type="checkbox"]')) || "rows differ or a checkbox is left"; })],
  ["remove-names", "WCAG 4.1.2 name, role, value: each tag's button is named \"Remove <value>\", + shows \"Add group\" / \"Add role\"", (p) =>
    p.evaluate(() => [...document.querySelectorAll(".tagset .tag")].every((t) => t.querySelector("button")?.getAttribute("aria-label") === `Remove ${t.textContent.trim()}`)
      && [...document.querySelectorAll('.tagset [data-action="pdMenu"]')].every((b) => /^Add (role|group)$/.test(b.textContent.trim())) || "a tag button without its name or + without its text")],
  ["touch-44", "WCAG 2.5.5 target size (enhanced) on phones: tag buttons and menu items >= 44px", (p) =>
    p.evaluate(() => innerWidth >= 640 || [...document.querySelectorAll(".tagset button")].every((b) => { const r = b.getBoundingClientRect(); return r.width >= 44 && r.height >= 44; }) || "a tag button under 44px")],
  ["aria-booleans", "WAI-ARIA: state attributes are true or false", (p) =>
    p.evaluate(() => [...document.querySelectorAll("[aria-expanded], [aria-selected], [aria-pressed]")].every((e) => ["aria-expanded", "aria-selected", "aria-pressed"].every((a) => !e.hasAttribute(a) || ["true", "false"].includes(e.getAttribute(a)))) || "empty aria boolean")],
];

(async () => {
  const b = await chromium.launch();
  const rows = []; let gateFail = 0;
  for (const [id, open, page, tab] of STATES) for (const theme of ["light", "dark"]) for (const w of [375, 768, 1440]) {
    const p = await b.newPage({ viewport: { width: w, height: HEIGHT[w] }, colorScheme: theme });
    const errs = []; p.on("pageerror", (e) => errs.push(e.message));
    await p.goto(`${BASE}plugin.html?standalone#${tab || "models"}`); await p.waitForTimeout(400);
    if (open) { try { await open(p); } catch (e) { errs.push(`open: ${e.message.split("\n")[0]}`); } }
    await p.addScriptTag({ path: AXE });
    const axe = await p.evaluate(async () => (await window.axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] } })).violations.map((v) => `${v.id} (${v.nodes.length})`));
    if (axe.length || errs.length) gateFail++;
    const res = [];
    for (const [cid, rule, fn] of CHECKS) { let r; try { r = await fn(p, page, id); } catch (e) { r = `error: ${e.message}`; } res.push({ id: cid, rule, ok: r === true, why: r === true ? "" : r }); }
    await p.screenshot({ path: `${OUT}/${id}-${theme}-${w}.png`, fullPage: !open || page });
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
})();
