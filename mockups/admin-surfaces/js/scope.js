// Scope showcase: which LiteLLM admin pages does the KeyConnect plugin take over?
// Page list = the real AI Gateway sidebar of LiteLLM v1.109.1 (read from the running mock). Ownership follows
// litellm-admin "One owner per thing", "Foreign objects are disabled", "KeyConnect model group guard",
// "Only admins are LiteLLM users", "Settings change through git".
import { html } from "./lib/html.js";
import { icon, badge, panel, table, segmented, toggle, stat, alert } from "./components/ui.js";
import { mount, render, toast } from "./kit.js";

// owner: kc = KeyConnect owns the data | guard = LiteLLM's, KeyConnect guards it | kpi = overlaps KeyConnect KPIs
//        ll = LiteLLM's own feature | unused = KeyConnect does not use it
// to: the KeyConnect page that replaces it | lock: the edge can make it read-only
// Cross-check 2026-12-15 (parallel run): LiteLLM 1.109.1 source + UI bundle vs KeyConnect code vs specs.
// w = what the page writes in LiteLLM; kc = what KeyConnect code does today; gap = finding (spec or code).
const P = (section, name, owner, today, extra = {}) => ({ section, name, owner, today, ...extra });
const PAGES = [
  P("AI Gateway", "Home", "ll", "LiteLLM spend and request totals.", { all: "Overview", w: "none", kc: "nothing" }),
  P("AI Gateway", "Virtual Keys", "kc", "Key limits edited here are put back at the next reconcile. A key created here is blocked and alerted.", { to: "Keys", lock: true, w: "/key/generate, update, delete, regenerate, block", kc: "reconciles rpm and parallel limits, blocks foreign keys", gap: "Key budget, tpm, model list and expiry are not reconciled in code; the spec says key limits are KeyConnect's." }),
  P("AI Gateway", "Playground", "ll", "Try a model with the admin's LiteLLM session.", { w: "inference only", kc: "routes it like any request" }),
  P("AI Gateway", "Models + Endpoints", "kc", "Deployments are KeyConnect accounts: edits are put back, except an admin pause (kc_status). Aliases and fallbacks here are LiteLLM's; cross-family ones are removed.", { to: "Account pool, Model catalog", lock: true, lockNote: "aliases and fallbacks stay writable", w: "/model/new, update, delete, /credentials, /config/update", kc: "reconciles kc_* fields, disables foreign deployments, reads admin pause" }),
  P("AI Gateway", "Agents", "ll", "LiteLLM agents.", { w: "/v1/agents", kc: "nothing", hide: "disable_agents_for_internal_users (not for admins)" }),
  P("AI Gateway", "Workflow Runs", "ll", "LiteLLM workflows.", { w: "none", kc: "nothing" }),
  P("AI Gateway", "Memory", "ll", "LiteLLM memory stores.", { w: "/v1/memory", kc: "nothing" }),
  P("AI Gateway", "MCP Servers", "ll", "LiteLLM owns MCP servers.", { w: "/v1/mcp/server, toolset", kc: "left alone on purpose" }),
  P("AI Gateway", "Skills", "ll", "LiteLLM skills.", { w: "/claude-code/plugins", kc: "nothing" }),
  P("AI Gateway", "Guardrails", "guard", "LiteLLM's. On KeyConnect model groups, reconcile switches off guardrails that change content.", { w: "/guardrails", kc: "disables default-on masking guardrails", gap: "Specs disagree on whether that disable is audited." }),
  P("AI Gateway", "Policies", "ll", "LiteLLM guardrail policies.", { w: "/policies, can install guardrails", kc: "nothing" }),
  P("AI Gateway", "Search Tools", "ll", "LiteLLM search tools.", { w: "/search_tools", kc: "nothing" }),
  P("AI Gateway", "Vector Stores", "ll", "LiteLLM vector stores.", { w: "/vector_store, /rag/ingest", kc: "nothing" }),
  P("AI Gateway", "Tool Policies", "ll", "LiteLLM tool policies.", { w: "/v1/tool/policy", kc: "nothing" }),
  P("Observability", "Usage", "kpi", "Spend per virtual key and team. No per-person, per-account, gift or quota view. Also manages LiteLLM's own subscription accounts.", { usage: "Usage", w: "/subscription_accounts (LiteLLM's own)", kc: "nothing", gap: "LiteLLM 1.109 has its own subscription-account feature here, separate from ours and never synced." }),
  P("Observability", "Model Leaderboard", "ll", "LiteLLM model insights.", { w: "none", kc: "nothing" }),
  P("Observability", "Cost Optimization", "guard", "LiteLLM cost suggestions; it can also create guardrails and change router settings.", { w: "/guardrails, /config/update router_settings", kc: "same guards as Guardrails and Router Settings", gap: "A second UI path to router settings and guardrails." }),
  P("Observability", "Logs", "ll", "Raw request logs. The spec keeps admins here for traffic and logs.", { w: "key drawer only", kc: "nothing (prompts not stored)" }),
  P("Observability", "Lens", "ll", "LiteLLM prompt lens (beta); its own service state.", { w: "/lens/*", kc: "nothing" }),
  P("Observability", "Guardrails Monitor", "ll", "LiteLLM guardrail results.", { w: "none", kc: "nothing" }),
  P("Access Control", "Teams", "kc", "Teams mirror Keycloak groups: edits are put back, a team created here is disabled.", { to: "Groups and rules", lock: true, w: "/team/new, update, delete, member_*", kc: "syncs one team per group, blocks foreign teams", gap: "Team budgets and member limits are not reconciled in code." }),
  P("Access Control", "Internal Users", "kc", "Only the 5 admin seats, created and removed by the identity sync.", { to: "People", lock: true, w: "/user/new, update, delete, /invitation/new", kc: "creates and removes the seats", gap: "A user added here is only logged, never removed: it can take a 6th seat." }),
  P("Access Control", "Organizations", "unused", "Enterprise only; KeyConnect does not use organizations.", { w: "/organization/* (licence gate)", kc: "nothing" }),
  P("Access Control", "Access Groups", "unused", "Access groups grant extra models to keys and teams, even past a team restriction.", { lock: true, w: "/v1/access_group", kc: "nothing", gap: "An access group can widen which models a KeyConnect key may call. No reconcile, no spec." }),
  P("Access Control", "Budgets", "kc", "Budget rows attach to keys, teams and tags; KeyConnect quota replaces them.", { to: "Groups and rules", lock: true, w: "/budget/new, update, delete", kc: "nothing", gap: "Not reconciled in code although the spec counts key limits as KeyConnect's." }),
  P("Developer Tools", "API Reference", "ll", "LiteLLM API docs.", { w: "none", kc: "nothing" }),
  P("Developer Tools", "AI Hub", "ll", "LiteLLM model hub; can make models public.", { w: "/model_group/make_public", kc: "nothing" }),
  P("Developer Tools", "Learning Resources", "ll", "External cookbook link.", { w: "none", kc: "nothing" }),
  P("Developer Tools", "Response Cache", "guard", "LiteLLM's. KeyConnect sends its requests with the cache off.", { w: "/cache/settings", kc: "cache off per request (hook)" }),
  P("Developer Tools", "Prompts", "ll", "LiteLLM prompt management.", { w: "/prompts", kc: "nothing" }),
  P("Developer Tools", "API Playground", "ll", "LiteLLM request transform tester.", { w: "dry run only", kc: "nothing" }),
  P("Developer Tools", "Tag Management", "ll", "LiteLLM tags.", { w: "/tag/*", kc: "nothing" }),
  P("Settings", "Router Settings", "guard", "Saves router_settings (routing strategy, fallbacks) to LiteLLM's DB; keys pinned in config.yaml are refused.", { lock: true, pin: true, w: "/config/update router_settings", kc: "strategy injected per request; cross-family fallbacks removed", gap: "Only keys set in config.yaml are protected; fallbacks and strategy are not pinned today." }),
  P("Settings", "Logging & Alerts", "guard", "Callbacks and alerting. config.yaml owns litellm_settings.callbacks, so LiteLLM refuses a UI change to it.", { pin: true, w: "/config/update litellm_settings", kc: "own callback pinned in config.yaml" }),
  P("Settings", "Admin Settings", "guard", "SSO and UI settings (incl. enable_chat_ui, moyai_url). KeyConnect deploys these from git.", { lock: true, pin: true, w: "/update/sso_settings, /update/ui_settings", kc: "SSO from env at deploy", gap: "UI settings are DB-writable; the spec says settings change through git." }),
  P("Settings", "Cost Tracking", "ll", "LiteLLM cost settings.", { w: "/config/cost_*", kc: "served cost map from KeyConnect" }),
  P("Settings", "UI Theme", "ll", "LiteLLM theme.", { w: "/update/ui_theme_settings", kc: "logo from env" }),
  P("Settings", "Telemetry", "ll", "LiteLLM telemetry (enterprise).", { w: "/telemetry/settings", kc: "nothing", hide: "LITELLM_TELEMETRY_DISABLED=true" }),
];
const SECTIONS = [...new Set(PAGES.map((p) => p.section))];
const OWNER = {
  kc: ["KeyConnect owns", "accent"], guard: ["LiteLLM, guarded", "warn"], kpi: ["Overlaps KeyConnect KPIs", "info"],
  ll: ["LiteLLM owns", ""], unused: ["Not used", ""],
};
// Endpoint names to confirm against v1.109.1 in a spike before the edge rule is written.
const BLOCK = ["/key/generate, /key/update, /key/regenerate, /key/delete, /key/service-account/generate", "/team/new, /team/update, /team/delete, /team/member_*",
  "/user/new, /user/update, /user/bulk_update, /user/delete, /invitation/new", "/model/new, /model/delete (/model/update stays: admin pause)", "/budget/new, /budget/update, /budget/delete", "/v1/access_group (POST, PUT, DELETE)",
  "/config/update, /update/sso_settings, /update/ui_settings", "/management/v1/budgets (Aria)"];

const S = { base: "owned", usage: true, edge: true, filter: "all" };

// fate of one LiteLLM page under the current choice
function fate(p) {
  if (S.base === "all") return { kind: "rebuild", label: `Rebuilt in KeyConnect${p.to ? `: ${p.to}` : p.all ? `: ${p.all}` : ""}` };
  if (p.owner === "kc") return S.edge ? { kind: "lock", label: `Read-only here, edit in ${p.to}${p.lockNote ? ` (${p.lockNote})` : ""}` } : { kind: "trap", label: `Use ${p.to}; edits here are put back` };
  if (p.owner === "kpi") return S.usage ? { kind: "port", label: "Also in KeyConnect: Usage (per person, account, quota)" } : { kind: "keep", label: "Stays in AI Gateway" };
  if (p.owner === "guard") return p.lock && S.edge ? { kind: "lock", label: "Read-only here, changed through git" } : p.pin ? { kind: "guard", label: "Stays; keys pinned in config.yaml are refused" } : { kind: "guard", label: "Stays; reconcile guards KeyConnect" };
  if (p.owner === "unused" && p.lock && S.edge) return { kind: "lock", label: "Read-only here (widens model access)" };
  if (p.owner === "unused") return { kind: "keep", label: "Stays; not used by KeyConnect" };
  return { kind: "keep", label: "Stays in AI Gateway" };
}
const FATE_TONE = { keep: "", guard: "warn", trap: "danger", lock: "info", port: "accent", rebuild: "accent" };
const FATE_ICON = { keep: "check", guard: "alert-triangle", trap: "alert-triangle", lock: "lock", port: "arrow-right", rebuild: "refresh" };

// KeyConnect plugin sidebar for the current choice: [section, [label, state]] state: have | new
function pluginNav() {
  const nav = [
    // all twelve approved on the mock (design D12); "have" = mocked and in the change
    ["Routing", [["Who answers?", "have"], ["No-drop report", "have"]]],
    ["Accounts", [["Account pool", "have"], ["Keys", "have"], ["Model catalog", "have"], ["Gateway health", "have"]]],
    ["Groups", [["Groups and rules", "have"], ["People", "have"], ["Gifts and asks", "have"]]],
    ["Oversight", [["Usage (opens metrics)", "have"], ["Audit log", "have"], ["Drift and alerts", "have"]]],
  ];
  if (S.base === "all") nav.push(["Rebuilt from LiteLLM", PAGES.filter((p) => !p.to && !p.usage).map((p) => [p.all || p.name, "new"])]);
  return nav;
}

function impact() {
  const all = S.base === "all";
  const newPages = pluginNav().flatMap(([, i]) => i).filter(([, s]) => s === "new").length;
  const traps = PAGES.filter((p) => fate(p).kind === "trap").length;
  const locked = PAGES.filter((p) => fate(p).kind === "lock").length;
  const size = all ? "XL" : 1 + (S.usage ? 1 : 0) + (S.edge ? 1 : 0) <= 1 ? "M" : S.usage && S.edge ? "L" : "M+";
  const upkeep = all ? "Every page re-checked against LiteLLM's API on each bump" : S.edge ? "Blocked-endpoint list re-checked by a conformance test on each bump" : "Claim conformance test only";
  return { newPages, traps, locked, size, upkeep };
}

function notes() {
  if (S.base === "all") return {
    gain: ["One place for admins, KeyConnect-shaped end to end."],
    cost: [
      "AI Gateway stays in the switcher anyway: LiteLLM has no setting to hide it, so admins still see two versions of each page.",
      `${PAGES.length} pages re-implemented on an API that changes between releases (this build already has Agents, Workflow Runs, Memory and Lens beta).`,
      "keyconnect-api calls LiteLLM's management API with the master key for every admin action, so LiteLLM's own audit shows KeyConnect, not the admin.",
      "Works against the project goal: thin plugin on unmodified, auto-updated LiteLLM.",
    ],
  };
  const gain = ["Admins edit KeyConnect-owned data where KeyConnect checks, audits and explains it.", "AI Gateway keeps every LiteLLM feature KeyConnect adds nothing to.", "Chat off, Aria can't write, Moyai left unused: no chat spend on admin keys, no keys minted for an outside host, no agent writing KeyConnect data."];
  const cost = ["Two new plugin pages (Keys, People) plus their API in keyconnect-api."];
  if (S.usage) { gain.push("Usage per person, account, gift and quota window, reusing the web client's All groups KPIs."); cost.push("One more page; KPI API reused."); }
  if (S.edge) { gain.push("No more silent revert: a write LiteLLM would lose fails at once in its UI."); cost.push("An edge rule plus a conformance test listing LiteLLM's write endpoints; LiteLLM shows a raw error on the blocked save."); }
  else cost.push(`${PAGES.filter((p) => p.owner === "kc").length} LiteLLM pages stay writable but get reverted within 5 minutes.`);
  return { gain, cost };
}

const decisionLine = () => `Scope decision: base=${S.base === "all" ? "port-everything" : "port-owned"}; usage=${S.base === "all" || S.usage ? "on" : "off"}; edge-write-block=${S.edge ? "on" : "off"}`;

const switcher = () => html`<ul class="sc-switch" aria-label="LiteLLM workspace switcher">
  ${[["AI Gateway", S.base === "all" ? "still listed" : "LiteLLM features", ""], ["KeyConnect", "plugin", "is-kc"],
    ["Chat", "off: enable_chat_ui false", "is-off"], ["Moyai", "unused: not gated", "is-off"]]
    .map(([n, sub, c]) => html`<li class="${c}">${icon(c === "is-off" ? "circle-x" : "layout-dashboard", "icon-sm")}<span>${n}<small>${sub}</small></span></li>`)}</ul>
  <div class="sc-off">${icon("circle-x", "icon-sm")}<span>Aria Agent (top bar, ⌘J)<small>off: edge refuses its writes</small></span></div>
  <p class="sc-fine">Not needed by KeyConnect. LiteLLM draws Chat, Moyai and Aria with no setting to remove them (checked in 1.109.1), so Chat is switched off, Aria's writes are refused and Moyai is left unused (design D10). Our own agent comes later: KeyConnect MCP tools plus the pi-agent-dashboard chat.</p>`;

const gatewayNav = () => html`<div class="sc-nav" aria-label="AI Gateway sidebar">${SECTIONS.map((sec) => html`<div class="nav-section">${sec}</div>
  ${PAGES.filter((p) => p.section === sec).map((p) => { const f = fate(p); return html`<div class="sc-item is-${f.kind}" title="${f.label}">${icon(FATE_ICON[f.kind], "icon-sm")}<span>${p.name}</span></div>`; })}`)}</div>`;

const kcNav = () => html`<div class="sc-nav" aria-label="KeyConnect plugin sidebar">${pluginNav().map(([sec, items]) => html`<div class="nav-section">${sec}</div>
  ${items.map(([n, s]) => html`<div class="sc-item is-${s}">${icon(s === "new" ? "plus" : s === "later" ? "hourglass" : "check", "icon-sm")}<span>${n}</span>${s === "new" ? html`<span class="sc-tag">new</span>` : s === "later" ? html`<span class="sc-tag faint">later</span>` : ""}</div>`)}`)}</div>`;

const legend = () => html`<div class="sc-legend">${[["keep", "stays in AI Gateway"], ["guard", "stays, guarded by reconcile"], ["trap", "writable, but reverted"], ["lock", "read-only (edge)"], ["port", "also in KeyConnect"], ["rebuild", "rebuilt in KeyConnect"]].map(([k, l]) => html`<span class="sc-item is-${k}">${icon(FATE_ICON[k], "icon-sm")}${l}</span>`)}</div>`;

function inventory() {
  const rows = PAGES.filter((p) => S.filter === "all" || p.owner === S.filter).map((p) => ({ p, f: fate(p) }));
  return table({
    caption: "Every page of LiteLLM's AI Gateway sidebar",
    columns: [
      { label: "Page", render: (r) => html`<div class="cell-main"><span>${r.p.name}</span><small>${r.p.section}</small></div>` },
      { label: "Owner", render: (r) => badge(OWNER[r.p.owner][0], OWNER[r.p.owner][1]) },
      { label: "Today", render: (r) => html`<span class="sc-today">${r.p.today}</span>` },
      { label: "LiteLLM writes", render: (r) => html`<code class="sc-code">${r.p.w || ""}</code>` },
      { label: "KeyConnect code", render: (r) => html`<span class="sc-today">${r.p.kc || ""}</span>${r.p.gap ? html`<div class="sc-gap">${icon("alert-triangle", "icon-sm")}${r.p.gap}</div>` : ""}` },
      { label: "With this choice", render: (r) => badge(r.f.label, FATE_TONE[r.f.kind], FATE_ICON[r.f.kind]) },
    ],
    rows,
  });
}

const CHAT_MOYAI = [
  ["Chat", "Chat UI for LLMs, MCPs, agents (/ui/chat/). On by default (enable_chat_ui defaults to true). Spends the admin's key.",
   "general_settings.enable_chat_ui: false in config.yaml. Config wins over the DB, the item turns grey and /ui/chat/* redirects home."],
  ["Aria Agent", "LiteLLM's admin agent (top bar, ⌘J). Its tools call /key, /team, /user and /budget writes with the admin's session; it picks a model from LiteLLM's list. Its Hide toggle is premium-only and per browser.",
   "The edge refuses the key, team, user and budget writes on the admin host (incl. /management/v1/budgets). The button stays but cannot change anything."],
  ["Moyai", "\"Cloud Coding Agent\": an external product. Its quick connect creates a LiteLLM virtual key (alias moyai-<host>) through POST /moyai/connect/exchange, a public route signed with the master key.",
   "Left alone (decided: keep the plugin lightweight). It stays visible and unused; a key it creates is blocked, audited and alerted by reconcile like any key created outside KeyConnect."],
];
const FINDINGS = [
  ["high", "Moyai mints virtual keys", "POST /moyai/connect/exchange creates a key on a public route. Reconcile blocks it as foreign within 5 minutes and alerts; not gated (decided)."],
  ["high", "Aria writes KeyConnect-owned data", "LiteLLM's admin agent calls /key, /team, /user and /budget writes as the admin: a third path next to Virtual Keys and Teams."],
  ["high", "Access groups can widen KeyConnect keys", "An access group grants models to a key or team even past the team restriction. No spec, no reconcile."],
  ["med", "Router settings are writable from two pages", "Router Settings and Cost Optimization save router_settings to LiteLLM's DB. Only keys pinned in config.yaml are refused; today only num_retries, retry_after and timeouts are pinned."],
  ["med", "A 6th LiteLLM user is only logged", "Users added in Internal Users are left for reconcile, but no code removes them."],
  ["med", "Key and team budgets are not reconciled", "Code reconciles rpm and parallel limits only. Budget, tpm, models and expiry edits stay."],
  ["low", "UI settings live in LiteLLM's DB", "Admin Settings writes enable_chat_ui, moyai_url, SSO and page visibility to the DB; the spec says settings change through git. Pin them in config.yaml."],
];
const RECO = [
  ["Keep one plugin", "Port the KeyConnect-owned pages (Keys, People, Model catalog) and add Usage. AI Gateway stays for LiteLLM's own features."],
  ["Switch off Chat, Moyai and Aria (decided)", "Pin enable_chat_ui: false in config.yaml; refuse Aria's writes in the gate; leave Moyai unused (reconcile blocks its key). Our own agent later: KeyConnect MCP tools + the pi-agent-dashboard chat."],
  ["Block KeyConnect-owned writes at the edge", "Add /v1/access_group and /budget/* writes; let /model/update through for the admin pause."],
  ["Pin what KeyConnect depends on in config.yaml", "routing_strategy, fallbacks: [], UI settings. LiteLLM then refuses UI writes instead of us reverting them."],
  ["Close the code gaps", "Remove extra LiteLLM users, reconcile key and team budgets, add access groups to the spec."],
];

const view = () => {
  const im = impact(), n = notes();
  return html`<main class="content sc">
  <div class="page-head"><div><h1>Which LiteLLM pages does KeyConnect take over?</h1>
    <p>Realm admins work in two workspaces of the LiteLLM admin site: LiteLLM's own AI Gateway and the KeyConnect plugin. Pick a scope and see where every page lands. The rule behind it is litellm-admin "One owner per thing": KeyConnect owns keys, key limits, teams, account deployments and the model map; LiteLLM owns aliases, fallbacks, guardrails, MCP servers and cache.</p></div>
    <a class="btn btn-ghost" href="index.html">${icon("chevron-left", "icon-sm")}Mocks</a></div>

  <section class="sc-controls" aria-label="Scope choice">
    <div><span class="sc-label">Base</span>${segmented([{ id: "owned", label: "Port KeyConnect-owned pages" }, { id: "all", label: "Port everything" }], S.base, "base", "Base scope")}</div>
    <div><span class="sc-label">Add-ons${S.base === "all" ? html` <span class="faint">(no effect: everything is rebuilt)</span>` : ""}</span><div class="row">
      ${toggle({ id: "t-usage", label: "Usage page from our KPIs", checked: S.base === "all" || S.usage, action: "usage" })}
      ${toggle({ id: "t-edge", label: "Block KeyConnect-owned writes at the edge", checked: S.edge, action: "edge" })}</div></div>
  </section>

  <div class="sc-stats">
    ${panel({ body: stat({ label: "New plugin pages", value: im.newPages }) })}
    ${panel({ body: stat({ label: "LiteLLM pages that revert edits", value: im.traps, sub: im.traps ? "admins can still save there" : "none" }) })}
    ${panel({ body: stat({ label: "Read-only in LiteLLM", value: im.locked, sub: S.edge ? "edge refuses the write" : "edge block off" }) })}
    ${panel({ body: stat({ label: "Size", value: im.size, sub: im.upkeep }) })}
  </div>

  <div class="sc-cols">
    ${panel({ title: "Switcher", sub: "Top left of the LiteLLM admin site", body: switcher() })}
    ${panel({ title: "AI Gateway sidebar", sub: "LiteLLM v1.109.1, every page", body: gatewayNav() })}
    ${panel({ title: "KeyConnect sidebar", sub: "The plugin, split by scope", body: kcNav() })}
    <div class="stack">
      ${panel({ title: "What admins gain", body: html`<ul class="sc-list">${n.gain.map((g) => html`<li>${icon("check", "icon-sm ok")}${g}</li>`)}</ul>` })}
      ${panel({ title: "What it costs", body: html`<ul class="sc-list">${n.cost.map((c) => html`<li>${icon("alert-triangle", "icon-sm warn")}${c}</li>`)}</ul>` })}
      ${S.edge && S.base === "owned" ? panel({ title: "Edge write-block", sub: "On the LiteLLM admin host only; keyconnect-api writes internally. Paths from the 1.109.1 source; a conformance test keeps them current.", body: html`<ul class="sc-list mono">${BLOCK.map((b) => html`<li>${icon("lock", "icon-sm")}${b}</li>`)}</ul>` }) : ""}
    </div>
  </div>
  ${legend()}

  <div class="sc-two">
    ${panel({ title: "Recommendation", sub: "From the cross-check of LiteLLM 1.109.1 against KeyConnect's code and specs", body: html`<ol class="sc-reco">${RECO.map(([t, d]) => html`<li><b>${t}</b><span>${d}</span></li>`)}</ol>` })}
    ${panel({ title: "Chat, Moyai and Aria: not used", sub: "Decided: Chat off, Aria refused, Moyai left alone (design D10)", flush: true, body: table({ caption: "Chat, Moyai and Aria",
      columns: [{ label: "Entry", key: "0" }, { label: "What it does", render: (r) => html`<span class="sc-today">${r[1]}</span>` }, { label: "How we turn it off", render: (r) => html`<span class="sc-today">${r[2]}</span>` }], rows: CHAT_MOYAI }) })}
  </div>

  ${panel({ title: "Cross-check findings", sub: "Where LiteLLM can change what KeyConnect relies on", flush: true, body: table({ caption: "Findings",
    columns: [{ label: "Risk", render: (r) => badge(r[0] === "high" ? "High" : r[0] === "med" ? "Medium" : "Low", r[0] === "high" ? "danger" : r[0] === "med" ? "warn" : "") }, { label: "Finding", render: (r) => html`<b>${r[1]}</b>` }, { label: "Detail", render: (r) => html`<span class="sc-today">${r[2]}</span>` }], rows: FINDINGS }) })}

  ${panel({ title: "Page inventory", sub: `${PAGES.length} pages`, flush: true,
    actions: segmented([{ id: "all", label: "All" }, { id: "kc", label: "KeyConnect owns" }, { id: "guard", label: "Guarded" }, { id: "kpi", label: "KPIs" }, { id: "ll", label: "LiteLLM" }, { id: "unused", label: "Not used" }], S.filter, "filter", "Filter by owner"),
    body: inventory() })}

  ${alert({ tone: "info", title: "Your pick", body: html`<code class="num">${decisionLine()}</code>`, actions: html`<button class="btn btn-sm" data-action="copy">${icon("copy", "icon-sm")}Copy</button>` })}
</main>`;
};

mount(view, {
  base: (el) => { S.base = el.dataset.value; render(); },
  usage: (el) => { S.usage = el.checked; render(); },
  edge: (el) => { S.edge = el.checked; render(); },
  filter: (el) => { S.filter = el.dataset.value; render(); },
  copy: async () => { try { await navigator.clipboard.writeText(decisionLine()); toast("Copied. Paste it in the chat."); } catch { toast(decisionLine()); } },
});
