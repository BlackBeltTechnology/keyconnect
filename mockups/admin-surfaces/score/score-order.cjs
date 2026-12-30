// Spare-order editor scorer (frontend-mockup-loop step 4): axe-core WCAG-AA gate + boolean rubric, score in code.
// Usage: NODE_PATH=tests/e2e/node_modules node mockups/admin-surfaces/score/score-order.cjs <mock base url> [outDir]
// Surfaces: group admin (group.html, My group > Spare order, the only order editor), realm admin (plugin.html#groups:
// allowed options only, no editor, spike S3) and the shared provider cap editor (plugin.html#pool, shared drawer, one cap
// changed; task 8.2a mock, awaiting approval).
// Widths 375 / 768 / 1440, light and dark. Exit 1 while a gate or rubric item fails.
const { chromium } = require("playwright");
const fs = require("fs");
const AXE = require.resolve("axe-core/axe.min.js");

const BASE = process.argv[2];
const OUT = process.argv[3] || "/tmp/kc-order-score";
fs.mkdirSync(OUT, { recursive: true });

const SURFACES = [
  { id: "group", url: "group.html", open: async (p) => { await p.$eval('[data-value="order"]', (e) => e.click()); }, root: "#main", skip: ["realm-no-editor", "caps-clear", "caps-floor"] },
  { id: "realm", url: "plugin.html?standalone#groups", open: async () => {}, root: "#main", scroll: "#h-order", only: ["labels", "targets", "no-overflow", "realm-no-editor"] },
  { id: "caps", url: "plugin.html?standalone#pool", root: ".drawer", only: ["labels", "targets", "no-overflow", "one-primary", "caps-clear", "caps-floor"],
    open: async (p) => { await p.click('[data-action="provAll"][data-open="1"]'); await p.click('[data-action="poolDetail"][data-id="a-shared-deepseek"]');
      await p.waitForTimeout(400); await p.fill("#cap-design", "50"); } },
];
let ROOT = "#main"; // the surface's root: checks and axe look inside it

// Each check: [id, rule cited, async (page) => true|string(reason)]
const CHECKS = [
  ["two-parts", "Gestalt common region + H8 (nngroup.com/articles/ten-usability-heuristics)", async (p) =>
    (await p.$$eval(".oe-part", (l) => l.length)) === 2 || "editor is not split into Try first + Sort"],
  ["default-visible", "H1 visibility of system status", async (p) =>
    (await p.$$eval('.oe-cards input[type=radio]:checked', (l) => l.length)) === 1 || "no strategy shown as selected"],
  ["hick", "Hick's law (lawsofux.com/hicks-law): <=3 top-level sorting choices", async (p) =>
    (await p.$$eval(".oe-cards > .oe-card", (l) => l.length)) <= 3 || "more than 3 sorting choices"],
  ["builder-hidden", "Progressive disclosure (nngroup.com/articles/progressive-disclosure)", async (p) =>
    (await p.$(".oe-custom")) === null || "custom builder shown before Custom is chosen"],
  ["labels", "Rubric 13: every input has a persistent label", async (p) =>
    p.$$eval(`${ROOT} select, ${ROOT} input`, (els) => { const bad = els.filter((e) => !(e.getAttribute("aria-label") || (e.id && document.querySelector(`label[for="${e.id}"]`)) || e.closest("label"))); return bad.length === 0 || `${bad.length} unlabeled controls`; })],
  ["targets", "Rubric 2 / WCAG 2.5.8: targets >= 24x24", async (p) =>
    p.$$eval(`${ROOT} button:not([disabled]), ${ROOT} select, .oe-card`, (els) => { const bad = els.filter((e) => { const r = e.getBoundingClientRect(); return r.width && (r.width < 24 || r.height < 24); }); return bad.length === 0 || `${bad.length} targets under 24px`; })],
  ["no-jargon", "H2 match the real world: no internal terms", async (p) =>
    p.$eval(".oe", (e) => { const t = e.innerText; const hit = ["sort key", "spareOrder", "Owner", "pins", "binding", "headroom", "in flight"].filter((w) => t.includes(w)); return hit.length === 0 || `jargon: ${hit.join(", ")}`; })],
  ["why-text", "H10 help: each strategy explains its effect", async (p) =>
    p.$$eval(".oe-card", (cs) => cs.every((c) => (c.querySelector(".oe-card-d")?.textContent || "").length > 30) || "a strategy has no explanation")],
  ["one-primary", "Rubric 6: exactly one primary action", async (p) =>
    p.$$eval(`${ROOT} .btn-primary`, (l) => l.filter((b) => b.offsetParent).length <= 1 || "more than one primary button")],
  ["no-overflow", "Reflow, WCAG 1.4.10: no horizontal scroll at 375px", async (p) =>
    p.evaluate(() => { const m = document.getElementById("main") || document.documentElement; return (m.scrollWidth <= m.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1) || `content is ${m.scrollWidth}px wide in ${m.clientWidth}px (page ${document.documentElement.scrollWidth}px)`; })],
  ["preview", "H1 visibility of system status: the editor shows its effect", async (p) =>
    (await p.$(".oe-preview .answer")) !== null || "no live preview next to the editor"],
  ["pin-effect", "H5 error prevention: each person tried first shows what they share", async (p) => {
    await p.evaluate(() => { const s = document.querySelector('[data-change$="Pin"]'); if (s && !document.querySelector(".oe-pins li")) { s.value = s.options[1].value; s.dispatchEvent(new Event("change", { bubbles: true })); } });
    await p.waitForTimeout(150);
    return p.$$eval(".oe-pins li", (l) => (l.length > 0 && l.every((li) => li.querySelector(".oe-pin-meta"))) || "pinned rows don't say what the person shares"); }],
  ["true-reason", "H1/H9: the preview's reason matches the order (no 'comes first by tried first')", async (p) =>
    p.$eval(".oe-preview, .oe-aside", (e) => !/comes first by tried first|by owner/i.test(e.innerText) || "preview reason is wrong").catch(() => true)],
  ["skip-explained", "H1: a person tried first who can't answer is explained", async (p) => {
    const sel = await p.$('[data-change$="Pin"]'); if (!sel) return true;
    const id = await p.$eval('[data-change$="Pin"]', (s) => [...s.options].find((o) => /Ben/.test(o.text))?.value);
    if (!id) return true; await p.selectOption('[data-change$="Pin"]', id); await p.waitForTimeout(150);
    return p.$eval(".oe-preview", (e) => /Ben/.test(e.innerText) || "preview does not say why Ben was skipped"); }],
  ["consistent-terms", "H4 consistency with the Who answers? page", async (p) =>
    p.evaluate(() => { const t = document.body.innerText; const hit = ["serves the next new conversation", "spare tokens", "yes, #", "Group's spare"].filter((w) => t.includes(w)); return hit.length === 0 || `old wording: ${hit.join(" | ")}`; })],
  ["save-visible", "H1/H3: the save action sits with the editor when there are changes", async (p) =>
    p.evaluate(() => { const e = document.querySelector(".oe"); const btn = [...document.querySelectorAll(".btn-primary")].find((b) => /Save/.test(b.textContent)); if (!btn) return "no save button"; const a = e.getBoundingClientRect(), b = btn.getBoundingClientRect(); return b.top - a.bottom < 400 || "save is far from the editor"; })],
  ["realm-no-editor", "Scope (spike S3): the realm admin sets allowed options only, the group admin owns the order", async (p) =>
    (await p.$(".oe")) === null && (await p.$("#h-order")) !== null || "realm page still has the order editor, or lost the allowed options"],
  ["caps-clear", "WCAG 2.4.11 focus not obscured: the changed cap stays above the Unsaved changes bar", async (p) =>
    p.evaluate(() => { const a = document.activeElement.getBoundingClientRect(), b = document.querySelector(".drawer .savebar")?.getBoundingClientRect();
      return (b && a.bottom <= b.top) || "the changed cap is under the bar, or no bar"; })],
  ["caps-floor", "H9 error recovery: a cap below this week's spend is explained inline and can't be saved", async (p) => {
    await p.fill("#cap-platform", "1"); await p.waitForTimeout(150);
    const r = await p.evaluate(() => { const i = document.getElementById("cap-platform"), e = document.getElementById(i.getAttribute("aria-describedby") || "-");
      const save = [...document.querySelectorAll(".drawer .savebar button")].find((b) => b.textContent.trim() === "Save");
      return (i.getAttribute("aria-invalid") === "true" && /spent .* can't go below/.test(e?.textContent || "") && save?.disabled) || "no inline reason, or Save still enabled"; });
    await p.fill("#cap-platform", "33.33"); await p.waitForTimeout(150); return r; }],
  ["reset-explained", "H3 user control: reset says what it restores", async (p) =>
    p.$$eval('[data-action$="eset"], [data-action="resetOrder"]', (l) => l.every((b) => (b.getAttribute("title") || "").length > 10) || "reset has no explanation")],
];

(async () => {
  const b = await chromium.launch();
  const rows = []; let gateFail = 0;
  for (const s of SURFACES) for (const theme of ["light", "dark"]) for (const w of [375, 768, 1440]) {
    const p = await b.newPage({ viewport: { width: w, height: 1000 }, colorScheme: theme });
    const errs = []; p.on("pageerror", (e) => errs.push(e.message));
    await p.addInitScript((t) => { try { localStorage.setItem("kc-theme-pref", t); } catch {} }, theme);
    await p.goto(BASE + s.url); await p.waitForTimeout(500);
    await p.evaluate((t) => document.documentElement.setAttribute("data-theme", t), theme);
    await s.open(p); await p.waitForTimeout(300);
    ROOT = s.root;
    if (s.scroll) await p.evaluate((sel) => document.querySelector(sel)?.scrollIntoView(), s.scroll);
    await p.addScriptTag({ path: AXE });
    const axe = await p.evaluate(async (root) => (await window.axe.run(document.querySelector(root) || document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] } })).violations.map((v) => `${v.id} (${v.nodes.length})`), s.root);
    if (axe.length) gateFail++;
    const res = [];
    for (const [id, rule, fn] of CHECKS.filter(([id]) => (!s.only || s.only.includes(id)) && !(s.skip || []).includes(id))) { let r; try { r = await fn(p); } catch (e) { r = `error: ${e.message}`; } res.push({ id, rule, ok: r === true, why: r === true ? "" : r }); }
    await p.screenshot({ path: `${OUT}/${s.id}-${theme}-${w}.png`, fullPage: true });
    rows.push({ s: s.id, theme, w, axe, res, errs }); await p.close();
  }
  await b.close();
  let pass = 0, n = 0; const fails = {};
  for (const r of rows) for (const c of r.res) { n++; if (c.ok) pass++; else (fails[c.id] ||= { rule: c.rule, where: [] }).where.push(`${r.s}/${r.theme}/${r.w}: ${c.why}`); }
  console.log(`GATE (axe WCAG-AA): ${gateFail ? "FAIL" : "pass"}`);
  for (const r of rows) if (r.axe.length || r.errs.length) console.log(`  ${r.s}/${r.theme}/${r.w}: axe ${r.axe.join(", ") || "-"} ${r.errs.length ? "| js " + r.errs[0] : ""}`);
  console.log(`RUBRIC: ${pass}/${n} = ${(pass / n).toFixed(3)}`);
  for (const [id, f] of Object.entries(fails)) console.log(`  FAIL ${id} [${f.rule}]\n    ${[...new Set(f.where)].slice(0, 4).join("\n    ")}`);
  console.log(`screens: ${OUT}`);
  process.exit(gateFail || pass < n ? 1 : 0);
})();
