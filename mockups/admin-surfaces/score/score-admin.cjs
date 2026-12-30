// Admin surfaces scorer (design D30, D31, ui-contract.md; frontend-mockup-loop step 4): axe WCAG-AA gate + boolean rubric, score in code.
// Usage: NODE_PATH=tests/e2e/node_modules node mockups/admin-surfaces/score/score-admin.cjs <mock base url> [outDir]
// States: every plugin and group admin page; one / ten / eleven signed out, 120 (count cap), the picker, a key form, a sign-in form, the shared drawer.
// Widths 375 / 768 / 1024 / 1440, light and dark. Exit 1 while a gate or rubric item fails.
const fs = require("fs");
const BASE = process.argv[2], OUT = process.argv[3] || "/tmp/kc-shared-score";

const add = async (p) => { await p.click('[data-action="sharedAdd"]'); };
const pick = (id, role) => async (p) => { await add(p); await p.fill("#sp-q", { anthropic: "claude", amazon_bedrock: "bedrock" }[id]); await p.click(`[data-id="${id}"][data-role="${role}"]`); };
const PAGES = [...["groups", "models", "people", "keys", "requests", "health", "audit"].map((t) => ({ id: `p-${t}`, url: `plugin.html?standalone#${t}` })),
  ...["members", "accounts", "order", "sharing", "audit"].map((t) => ({ id: `g-${t}`, url: "group.html", open: async (p) => { await p.evaluate((v) => document.querySelector(`.sidebar [data-value="${v}"]`)?.click(), t); } }))];
const STATES = [...PAGES,
  { id: "one", q: "" }, { id: "ten", q: "&signedout=10" }, { id: "eleven", q: "&signedout=10&arrive", wait: 5300 }, { id: "many", q: "&signedout=50" },
  { id: "dismissed", q: "&signedout=10", open: async (p) => { await p.click('[data-action="noticeClose"]'); } },
  { id: "picker", q: "", open: add }, { id: "key", q: "", open: pick("amazon_bedrock", "key") }, { id: "login", q: "", open: pick("anthropic", "login") },
  { id: "signin", q: "", open: async (p) => { await pick("anthropic", "login")(p); await p.click('[data-action="sharedAddOk"]'); } },
  { id: "signin-paste", q: "", open: async (p) => { await pick("anthropic", "login")(p); await p.click('[data-action="sharedAddOk"]'); await p.click('[data-action="spPaste"]'); } },
  { id: "drawer", q: "", open: async (p) => { await p.click('[data-action="provToggle"][data-id="chatgpt"]'); await p.click('[data-action="poolDetail"][data-id="a-shared-chatgpt"]'); } },
];
const rect = "const R=(e)=>e.getBoundingClientRect(), V=(e)=>e&&R(e).width>0&&R(e).height>0&&getComputedStyle(e).visibility!=='hidden', D=(q,r=document)=>[...r.querySelectorAll(q)].filter(V);";
const js = (body) => (p) => p.evaluate(`(()=>{${rect}${body}})()`);
// [id, rule cited, check => true | "reason"]
const CHECKS = [
  ["nav-one-line", "Gestalt similarity: every sidebar item is one line and equally tall", js(`const h=D(":is(.pl-nav .nav-link,.sidebar .nav-link,[data-sidebar=menu-button])").map(e=>Math.round(R(e).height));return new Set(h).size<=1||"heights "+[...new Set(h)]`)],
  ["nav-label-whole", "H6 recognition: no item label is cut off or wrapped", js(`const bad=D(":is(.pl-nav .nav-link,.sidebar .nav-link,[data-sidebar=menu-button])").filter(e=>{const t=document.createTreeWalker(e,4),rs=[];for(let x;x=t.nextNode();){if(x.parentElement.closest(".sr-only"))continue;const r=document.createRange();r.selectNodeContents(x);rs.push(...r.getClientRects())}return rs.some(x=>x.width>1&&x.right>R(e).right+1)});return !bad.length||bad.map(e=>e.textContent.trim())+" cut"`)],
  ["nav-current", "H1 visibility: the current page has a filled row, no bent edge marker", js(`const e=document.querySelector(':is(.pl-nav,.sidebar,[data-sidebar=sidebar]) [aria-current="page"]');if(!e)return true;const c=getComputedStyle(e);const f=!/rgba\\(0, 0, 0, 0\\)|transparent/.test(c.backgroundColor);return (f&&!(c.boxShadow!=="none"&&parseFloat(c.borderRadius)>0))||"bg "+c.backgroundColor+" shadow "+c.boxShadow.slice(0,40)`)],
  ["nav-current-seen", "H1 visibility: the current page is fully in view, also in the phone's strip", js(`const e=document.querySelector(':is(.pl-nav,.sidebar,[data-sidebar=sidebar]) [aria-current="page"]');if(!e)return true;const r=R(e);if(e.closest(".sidebar")&&innerWidth<=900)return true;return (r.left>=-1&&r.right<=innerWidth+1)||"right edge "+Math.round(r.right)+" of "+innerWidth`)],
  ["count-shape", "Material 3 badge: a circle for 1 digit, a pill for more; never narrower than tall", js(`const e=D(".nav-count,[data-sidebar=menu-badge]")[0];if(!e)return true;const r=R(e);return (r.width>=r.height-.1&&Math.abs(r.height-20)<.6&&r.width<=34)||r.width.toFixed(1)+"x"+r.height.toFixed(1)`)],
  ["count-solid", "Von Restorff: the count is the one filled mark in the sidebar", js(`if(!D(".nav-count,[data-sidebar=menu-badge]")[0])return true;const c=getComputedStyle(D(".nav-count,[data-sidebar=menu-badge]")[0]);return !/rgba\\(0, 0, 0, 0\\)/.test(c.backgroundColor)||"outlined"`)],
  ["count-cap", "Material 3 badge: at most 3 characters", js(`if(!D(".nav-count,[data-sidebar=menu-badge]")[0])return true;const t=D(".nav-count,[data-sidebar=menu-badge]")[0].firstChild.textContent.trim();return t.length<=3||t`)],
  ["count-centred", "Alignment: the count is centred on its row", js(`const e=D(".nav-count,[data-sidebar=menu-badge]")[0];if(!e)return true;const a=R(e),b=R(e.closest(".nav-link,[data-sidebar=menu-button],header"));return Math.abs((a.top+a.bottom-b.top-b.bottom)/2)<=1||"off centre"`)],
  ["nav-ends-align", "Gestalt continuity: marks at the end of rows share one right edge", js(`if(innerWidth<=760)return true;const x=D(".nav-count,[data-sidebar=menu-badge],.nav-ext").map(e=>Math.round(R(e).right));if(x.length<2)return true;return Math.max(...x)-Math.min(...x)<=1||x.join()`)],
  ["one-card", "Material 3: one message at a time", js(`return D(".notice").length<=1||D(".notice").length+" cards"`)],
  ["card-size", "The card leaves the page usable: at most 40% of the height", js(`const e=D(".notice")[0];return !e||R(e).height<=innerHeight*.4||Math.round(R(e).height)+"px"`)],
  ["card-edges", "Gestalt continuity: the title row (icon first), text, list and action share the left edge; the list reaches the close button's edge", js(`const n=D(".notice")[0];if(!n)return true;const b=D(".notice-ic,p,.notice-list,.notice-act,[data-act]",n).filter(e=>!e.closest("li")).map(e=>Math.round(R(e).left));const l=D(".notice-list",n)[0],x=D('[data-action="noticeClose"],.notice [aria-label=Dismiss]',n)[0];const right=!l||Math.abs(R(l).right-R(x).right)<=1;return (Math.max(...b)-Math.min(...b)<=1&&right)||"lefts "+b+(right?"":", list ends "+Math.round(R(x).right-R(l).right)+"px early")`)],
  ["card-no-stripe", "Anti-slop: no coloured side stripe on a rounded card", js(`const n=D(".notice")[0];if(!n)return true;const c=getComputedStyle(n);return c.borderLeftWidth===c.borderRightWidth||"side stripe"`)],
  ["card-covers-nothing", "WCAG 2.4.11 focus not obscured: scrolled to the end, nothing ends under the card", js(`const n=D(".notices")[0],m=document.getElementById("main");if(!n||document.querySelector(".modal,.drawer,[data-slot=dialog],[data-slot=sheet]"))return true;const t=m.scrollTop;m.scrollTop=m.scrollHeight;const c=R(n);const bad=D("button,a,select,input",m).filter(e=>{const r=R(e);return r.right>c.left&&r.left<c.right&&r.bottom>c.top&&r.top<c.bottom&&r.top<innerHeight});m.scrollTop=t;return !bad.length||bad.length+" controls under it"`)],
  ["one-primary", "Rubric 6: one primary action per view", js(`const s=document.querySelector(".modal,.drawer,[data-slot=dialog],[data-slot=sheet]")||document;const b=D(".btn-primary,[data-variant=default]",s);return b.length<=1||b.map(e=>e.textContent.trim())+""`)],
  ["one-word", "H4 consistency: one name for one state", js(`const bad=D(".prov-panel,[data-slot=provider-panel]").filter(e=>{const h=(e.querySelector(".panel-sub")||e.querySelector("header")).innerText;return /signed out/.test(h)&&/refresh failing/.test(h)});return !bad.length||bad.length+" providers say it twice"`)],
  ["targets", "WCAG 2.5.8: 24px, and 44px for touch on a phone (dialogs, notification)", js(`const s=document.querySelector(".modal,.drawer,[data-slot=dialog],[data-slot=sheet]")||document.querySelector(".notice,[data-slot=toast]")||document.body,min=innerWidth<=640?44:24;const bad=D("button,select,input",s).filter(e=>R(e.closest("label")||e).height<Math.min(min,e.closest("label")?24:min)-.5);return !bad.length||bad.length+" under "+min+"px: "+bad.slice(0,3).map(e=>(e.textContent.trim()||e.id||e.title)+" "+Math.round(R(e).height))`)],
  ["no-overflow", "WCAG 1.4.10 reflow", js(`const m=document.getElementById("main"),d=document.querySelector(".modal-body,.drawer-body,[data-slot=dialog-body],[data-slot=sheet-body]");return (document.documentElement.scrollWidth<=innerWidth+1&&m.scrollWidth<=m.clientWidth+1&&(!d||d.scrollWidth<=d.clientWidth+1))||"overflow"`)],
  ["brand", "Style: the orange key heads every sidebar", js(`if(innerWidth<=900)return true;const m=D(".brand-mark")[0];return (!!m&&getComputedStyle(m).backgroundColor===getComputedStyle(Object.assign(document.body.appendChild(document.createElement("i")),{style:"color:var(--accent)"})).color)||"no key mark"`)],
  ["one-line-intro", "NN/g concise copy: a page intro is one short sentence", js(`const t=D(".page-head p")[0]?.innerText||"";return t.length<=80||t.length+" characters"`)],
  ["type-scale", "Style: only the type scale's sizes", js(`const ok=[12,13,14,16,20,26,32];const bad=[...new Set(D("#main *,.pl-nav *,[data-sidebar=sidebar] *,.modal *,.drawer *,[data-slot=dialog] *,[data-slot=sheet] *,[data-slot=toast] *,.notice *").filter(e=>[...e.childNodes].some(n=>n.nodeType===3&&n.textContent.trim())).map(e=>[parseFloat(getComputedStyle(e).fontSize),e]).filter(([x])=>!ok.some(o=>Math.abs(o-x)<.3)).map(([x,e])=>x+"px "+e.tagName+"."+e.className))];return !bad.length||bad.slice(0,4).join()`)],
  ["one-family", "Style: Geist and Geist Mono only", js(`const bad=[...new Set(D("body *").map(e=>getComputedStyle(e).fontFamily.split(",")[0].replace(/"/g,"")).filter(f=>!/^Geist( Mono)?$/.test(f)))];return !bad.length||bad.join()`)],
  ["amber-rationed", "Von Restorff: amber fills only the key mark, the main action and marks that wait for you", js(`const a=getComputedStyle(document.querySelector(".brand-mark")||document.body).backgroundColor;const bad=D("#main *,.modal *,.drawer *,[data-slot=dialog] *,[data-slot=sheet] *").filter(e=>getComputedStyle(e).backgroundColor===a&&!e.closest(".btn-primary,[data-variant=default],.brand-mark,.count,.switch,.fill,.track,input,.q-owner,.seg,[class*=bar],.legend,.key")&&!/swatch|dot|bar|fill|seg/.test(e.className));return !bad.length||[...new Set(bad.map(e=>e.className))].slice(0,3).join("; ")`)],
  ["section-titles", "H4 consistency: sidebar section titles look the same in both apps", js(`const e=D(".nav-section")[0];return !e||getComputedStyle(e).textTransform==="none"||"uppercase"`)],
  ["dialog-fits", "The dialog's actions are in view without scrolling the page", js(`const m=document.querySelector(".modal,.drawer,[data-slot=dialog],[data-slot=sheet]");return !m||(R(m).bottom<=innerHeight+1&&R(m).top>=-1)||"ends at "+Math.round(R(m).bottom)`)],
];
module.exports = { CHECKS }; // also run on the built plugin (tests/e2e/plugin-built.spec.ts "design score")
if (require.main === module) (async () => {
  const { chromium } = require("playwright"), AXE = require.resolve("axe-core/axe.min.js");
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch(), fails = {}, axeFails = [], errs = []; let pass = 0, n = 0;
  for (const st of STATES) for (const theme of ["light", "dark"]) for (const [w, h] of [[375, 812], [768, 1024], [1024, 768], [1440, 900]]) {
    const p = await b.newPage({ viewport: { width: w, height: h }, colorScheme: theme });
    p.on("pageerror", (e) => errs.push(`${st.id}: ${e.message}`)); p.on("console", (m) => m.type() === "error" && errs.push(`${st.id}: ${m.text()}`));
    await p.goto(`${BASE}/${st.url || `plugin.html?standalone${st.q}#pool`}`); await p.waitForSelector("#main");
    await p.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme);
    if (st.wait) await p.waitForTimeout(st.wait); if (st.open) await st.open(p);
    await p.waitForTimeout(350); await p.screenshot({ path: `${OUT}/${st.id}-${theme}-${w}.png` });
    for (const [id, , fn] of CHECKS) { n++; const r = await fn(p); if (r === true) pass++; else (fails[id] ||= new Map()).set(`${r}`, [...(fails[id].get(`${r}`) || []), `${st.id}/${w}/${theme[0]}`]); }
    await p.addScriptTag({ path: AXE });
    const v = await p.evaluate(async () => (await axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] })).violations.map((x) => `${x.id}: ${x.nodes[0].target}`));
    if (v.length) axeFails.push(`${st.id}/${w}/${theme}: ${v.join("; ")}`);
    await p.close();
  }
  await b.close();
  for (const [id, rule] of CHECKS) { const f = fails[id]; console.log(`${f ? "FAIL" : "PASS"} ${id} · ${rule}`); if (f) for (const [r, where] of [...f].slice(0, 4)) console.log(`     ${r}  [${where.length}x, ${where.slice(0, 3).join(" ")}]`); }
  console.log(`GATE axe: ${axeFails.length || "0 violations"}`); axeFails.slice(0, 6).forEach((x) => console.log("     " + x));
  console.log(`GATE console: ${errs.length || "0 errors"}`); [...new Set(errs)].slice(0, 4).forEach((x) => console.log("     " + x));
  console.log(`RUBRIC: ${pass}/${n} = ${(100 * pass / n).toFixed(1)}%, ${CHECKS.length - Object.keys(fails).length}/${CHECKS.length} rules clean`);
  process.exit(pass === n && !axeFails.length && !errs.length ? 0 : 1);
})();
