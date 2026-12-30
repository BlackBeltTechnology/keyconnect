// KeyConnect plugin UI (realm admins), rendered inside the LiteLLM admin site's plugin iframe.
// LiteLLM posts {type: "litellm-auth", session_claim} to this frame; we send it to our backend's
// /api/plugin-auth (the mock server decrypts it) and show who we are. Standalone it still works on fixtures.
import { html } from "./lib/html.js";
import { duration } from "./lib/format.js";
import { providerMark, icon, button, badge, quiet, panel, table, field, select, input, modal, drawer, kv, avatar, alert, emptyState } from "./components/ui.js";
import { mount, render, openOverlay, refreshOverlay, closeOverlay, toast } from "./kit.js";
import { ACCOUNTS, AUDIT, GROUPS, PEOPLE, PROVIDERS, RULES, REALM_DEFAULT_ORDER, person } from "./data.js";
import { KEY_INFO, ALL_KEYS, binding } from "./rank.js";
import { windowsCell, accountStatus } from "./views.js";
import { orderSentence } from "./order-editor.js";
import { keysPage, pageActions } from "./plugin-pages.js";
import { INVITE_LINKS, REALM_INVITE_MAX_DAYS } from "./plugin-data.js";
import { modelsPage, modelActions } from "./plugin-models.js";
import { peoplePage, requestsPage, healthPage, adminActions, providerHead } from "./plugin-admin.js";
import { sharedActions } from "./plugin-shared.js";

const S = {
  tab: "groups", provClosed: new Set(Object.keys(PROVIDERS)),
  auth: { state: window.parent === window ? "standalone" : "waiting" },
  pool: { group: "all", provider: "all", status: "all" },
  grp: { sel: "platform", draft: null },
  noticeGone: new Set(), // notifications put away (D30)
  caps: {}, // per shared account: draft caps while unsaved (8.2a mock)
  audit: { group: "all", source: "all", q: "", when: "all", outcome: "all" },
};
// First run (mock: ?first): a fresh install, only the first realm admin, no group, no accounts yet.
const ME = "u-ben";
if (new URLSearchParams(location.search).has("first")) {
  GROUPS.length = 0; ACCOUNTS.length = 0; AUDIT.length = 0;
  const me = PEOPLE.find((p) => p.id === ME); PEOPLE.length = 0; PEOPLE.push({ ...me, home: null, askOnly: [], roles: ["admin"] });
  S.first = { name: "", err: "" };
}
// Many signed out at once (mock: ?signedout=10).
const more = Math.min(50, Number(new URLSearchParams(location.search).get("signedout")) || 0) - 1;
if (more > 0) { const base = ACCOUNTS.find((a) => a.id === "a-shared-chatgpt"), kinds = ["anthropic", "gemini", "copilot", "chatgpt"], teams = ["Research", "Support", "Sales", "Marketing", "Finance"];
  for (let i = 0; i < more; i++) { const provider = kinds[i % kinds.length]; ACCOUNTS.push({ ...base, id: `a-shared-out-${i}`, provider, name: `${teams[i % teams.length]} ${PROVIDERS[provider].name}${i >= 20 ? ` ${i}` : ""}` }); } }
// One more signs out while the page is open (mock: ?arrive, after 5 s; add &signedout=10 for many).
if (new URLSearchParams(location.search).has("arrive")) setTimeout(() => {
  ACCOUNTS.push({ ...ACCOUNTS.find((a) => a.id === "a-shared-chatgpt"), id: "a-shared-late", provider: "gemini", name: "Company Gemini", status: "refresh_failing", failingSince: "just now", outSeq: 1 });
  render();
}, 5000);
// Sidebar sections split by scope, in the style of LiteLLM's AI Gateway sidebar. [id, label, icon]; id null = later.
/** The phone's menu strip scrolls: keep the current page in view. */
const seeCurrent = () => document.querySelector('.pl-nav [aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "center" });
const NAV = [
  ["Setup", [["groups", "Groups", "users-group"], ["models", "Models", "list-details"], ["pool", "Accounts", "server"]]],
  ["People and access", [["people", "People", "users"], ["keys", "Keys", "key"]]],
  ["Operations", [["requests", "Requests", "route"], ["health", "Health", "activity"], ["audit", "Audit log", "history"]]],
];

// ---------------------------------------------------------------- auth via LiteLLM claim
// Only LiteLLM, our parent frame, may hand us the claim (admin-plugin "Plugin accepts messages only from LiteLLM").
// The proxy serves LiteLLM and the plugin on one origin, so the parent's origin is ours.
window.addEventListener("message", async (e) => {
  if (e.source !== window.parent || e.origin !== location.origin) return;
  if (e.data?.type !== "litellm-auth" || !e.data.session_claim) return;
  try {
    const r = await fetch("api/plugin-auth", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_claim: e.data.session_claim }) });
    const j = await r.json();
    S.auth = r.ok ? { state: "ok", user: j.user_id, role: j.user_role, exp: j.exp, origin: e.origin } : { state: "bad", reason: j.detail || r.status };
  } catch (err) { S.auth = { state: "bad", reason: "plugin backend not reachable" }; }
  render();
});

const ident = () => {
  const a = S.auth;
  if (a.state === "ok") return html`<div class="pl-ident" title="Claim from ${a.origin}">${icon("shield-check", "icon-sm ok")}<span><b class="num">${a.user}</b><small>${a.role} · via LiteLLM</small></span></div>`;
  if (a.state === "bad") return html`<div class="pl-ident">${icon("alert-triangle", "icon-sm warn")}<span>Claim refused<small>${a.reason}</small></span></div>`;
  if (a.state === "waiting") return html`<div class="pl-ident">${icon("hourglass", "icon-sm")}<span>Signing in<small>waiting for LiteLLM</small></span></div>`;
  return html`<div class="pl-ident">${icon("info-circle", "icon-sm")}<span>Standalone preview<small>no LiteLLM sign-in</small></span></div>`;
};

// ---------------------------------------------------------------- shell
/** Shared sign-ins the provider ended (design D30): a notification on every page until one is fixed or put away; the red
 *  count in the sidebar and the red row on Accounts and providers stay until it is signed in again. */
const isExpired = (a) => a.shared && a.status === "refresh_failing";
const againBtn = (a, variant = "") => button({ label: "Sign in again", size: "sm", variant, action: "sharedRelogin", attrs: `data-id="${a.id}" aria-label="Sign in again to ${a.name}"` });
const NOTICE_ROWS = 3;
/** Always one card, however many are signed out: one account in full, more as a short list with "Show all". */
function notices() {
  const open = ACCOUNTS.filter((a) => isExpired(a) && !S.noticeGone.has(a.id)).sort((x, y) => (y.outSeq || 0) - (x.outSeq || 0)), n = open.length, a = open[0];
  if (!n) return "";
  const card = (title, body) => html`<aside class="notices" aria-label="Notifications"><div class="notice" role="alert"><span class="notice-ic">${icon("alert-circle")}</span>
    <div class="grow"><b>${title}</b></div>${button({ icon: "x", variant: "ghost", size: "sm", title: "Dismiss", action: "noticeClose" })}${body}</div></aside>`;
  if (n === 1) return card(`${a.name} is signed out`, html`<p>Groups can't use it.</p>
    <div class="row notice-act">${againBtn(a)}${S.tab !== "pool" ? button({ label: "Show account", size: "sm", variant: "ghost", action: "noticeShow", attrs: `data-id="${a.id}"` }) : ""}</div>`);
  return card(`${n} shared accounts are signed out`, html`<p>Groups can't use them.</p>
    <ul class="notice-list">${open.slice(0, NOTICE_ROWS).map((x) => html`<li><span>${x.name}${x.outSeq ? html` <b class="notice-new">New</b>` : ""}</span>${againBtn(x)}</li>`)}</ul>
    ${button({ label: n > NOTICE_ROWS ? `Show all ${n}` : "Show them", size: "sm", action: "noticeAll", attrs: "data-act" })}`);
}
// LiteLLM draws the top bar (workspace switcher, account, theme); the plugin draws only its sidebar and page.
const navItem = ([id, label, ic]) => id
  ? html`<button class="nav-link" data-action="tab" data-value="${id}" aria-current="${S.tab === id ? "page" : "false"}">${icon(ic, "icon-sm")}${label}${id === "pool" && ACCOUNTS.some(isExpired) ? html`<span class="nav-count" title="Signed out">${ACCOUNTS.filter(isExpired).length > 99 ? "99+" : ACCOUNTS.filter(isExpired).length}<span class="sr-only"> signed out</span></span>` : ""}</button>`
  : html`<span class="nav-link is-later" aria-disabled="true" title="Planned after this change">${icon(ic, "icon-sm")}${label}<span class="later">later</span></span>`;
const view = () => html`<div class="pl-shell">
  <nav class="pl-nav" aria-label="KeyConnect">
    <div class="brand"><span class="brand-mark" aria-hidden="true">${icon("key", "icon-sm")}</span>KeyConnect</div>
    ${NAV.map(([title, items]) => html`<div class="nav-section">${title}</div>${items.map(navItem)}`)}
    <a class="nav-link" href="http://kc.localhost:8443/metrics?scope=all" target="_blank" rel="noopener">${icon("chart-bar", "icon-sm")}Usage<span class="sr-only"> (opens the web client in a new tab)</span>${icon("external-link", "icon-sm nav-ext")}</a>
    <div class="sidebar-foot">${ident()}</div>
  </nav>
  <main class="pl-body" id="main">${{ groups: groupsPage, models: modelsPage, people: peoplePage, keys: keysPage, pool: poolPage, requests: requestsPage, health: healthPage, audit: auditPage }[S.tab]()}</main>
  ${notices()}
</div>`;

// ---------------------------------------------------------------- 2. account pool
/** One meter per account: the window that runs out first for the group (the owner's limit marked). */
function tightestCell(a) {
  if (a.plan === "rate_limited") return html`<span class="muted text-xs">${a.slots - a.inflight} of ${a.slots} parallel requests free</span>`;
  if (a.plan === "metered") return html`<div class="cell-main">${a.price ? html`<span class="tnum">$${a.price.in.toFixed(2)} in · $${a.price.out.toFixed(2)} out <span class="muted">per 1M tokens</span></span>` : html`<span class="muted">Price from the price list</span>`}<small>$${a.spent7d.toFixed(2)} of $${a.budget} spent this week</small></div>`;
  const w = a.windows.reduce((m, x) => (x.used > m.used ? x : m), a.windows[0]);
  const tone = a.limit != null && w.used >= a.limit ? "danger" : "";
  return html`<div class="win" title="${w.name} window: ${w.used}% used, resets in ${duration(w.resetIn)}.${a.limit == null ? "" : ` The mark is where others must stop (${a.limit}%).`}"><span>${w.name}</span>
    <span class="track"><span class="fill ${tone}" data-w="${w.used}"></span>${a.limit == null ? "" : html`<span class="lim" data-left="${a.limit}"></span>`}</span>
    <span class="tnum nowrap">${w.used}%${tone ? html` <b class="text-danger">over the share</b>` : ""}<span class="faint"> · resets ${duration(w.resetIn)}</span></span></div>`;
}
function poolPage() {
  const f = S.pool;
  const inGroup = (a) => f.group === "all" || a.group === f.group || a.shared;
  const gifts = ACCOUNTS.filter((a) => f.group === "all" || a.group === f.group).flatMap((a) => a.gifts.map((g) => ({ ...g, account: a })));
  const rows = ACCOUNTS.filter((a) => inGroup(a) && (f.provider === "all" || a.provider === f.provider) && (f.status === "all" || (f.status === "signed_out" ? isExpired(a) : a.status === f.status)));
  const provs = Object.keys(PROVIDERS).filter((p) => rows.some((a) => a.provider === p));
  const opt = (id, label, cur, opts) => field({ id, label, control: html`<select class="select" id="${id}" data-change="poolFilter" data-key="${id.slice(2)}">${opts.map(([v, l]) => html`<option value="${v}" ${v === cur ? "selected" : ""}>${l}</option>`)}</select>` });
  const cols = [
    { label: "Account", render: (a) => html`<button class="link-cell" data-row-main data-action="poolDetail" data-id="${a.id}" title="Details of ${a.name}"><span>${a.name}</span><small>${a.shared ? html`Shared with all groups · ${isLogin(a) ? `managed by ${person(a.managedBy).name}` : `key ends ${a.keyEnd}`}` : a.groupAccount ? whose(a) : `${person(a.owner).name} · ${a.group} · ${a.tier}`}</small></button>` },
    { label: "Status", render: (a) => (isExpired(a) ? badge("Signed out", "danger", "alert-circle") : accountStatus(a)) },
    { label: "Quota, or price per token", render: (a) => (isExpired(a) ? againBtn(a) : tightestCell(a)) },
    { label: "Others may use", align: "right", render: (a) => (a.shared ? html`<span class="muted text-sm">each group's cap</span>` : a.limit == null ? html`<span class="muted">all, when shared</span>` : html`<span class="tnum">${a.plan === "metered" ? `$${(a.budget * a.limit) / 100}` : `${a.limit}%`}</span>`) },
  ];
  return html`<div class="page-head"><div><h1>Accounts</h1><p>Every connected account, by provider.</p></div>
    ${button({ label: "Add shared provider", icon: "plus", variant: "primary", action: "sharedAdd" })}</div>
  <div class="toolbar-row">
    ${opt("f-group", "Group", f.group, [["all", "All groups"], ...GROUPS.map((g) => [g.name, g.name])])}
    ${opt("f-provider", "Provider", f.provider, [["all", "All providers"], ...Object.entries(PROVIDERS).map(([k, v]) => [k, v.name])])}
    ${opt("f-status", "Status", f.status, [["all", "Any status"], ["active", "Active"], ["signed_out", "Shared, signed out"], ["refresh_failing", "Refresh failing"], ["admin_disabled", "Paused by an admin"]])}
  </div>
  ${provs.length ? html`<div class="pool-sub"><p class="muted text-sm">${rows.length} ${rows.length === 1 ? "account" : "accounts"}</p><div class="tool-actions">${button({ label: "Expand all", size: "sm", variant: "ghost", action: "provAll", attrs: 'data-open="1"' })}${button({ label: "Collapse all", size: "sm", variant: "ghost", action: "provAll", attrs: 'data-open="0"' })}</div></div>
  <div class="stack prov-stack">${provs.map((p) => provPanel(p, table({ caption: `${PROVIDERS[p].name} accounts`, rowMain: true, columns: cols, rows: rows.filter((a) => a.provider === p) }), rows.filter((a) => a.provider === p)))}</div>`
    : emptyState({ icon: "filter", title: "No account matches", body: "Clear a filter to see more." })}
  <div class="mt-6">${panel({ title: "Gifts", sub: "Tokens one person gives another from their account.", flush: true, body: gifts.length ? table({ caption: "Gifts", columns: [
    { label: "From", render: (g) => html`<div class="cell-main"><span>${person(g.account.owner).name}</span><small>${g.account.name} · ${g.account.group}</small></div>` },
    { label: "To", render: (g) => person(g.to).name },
    { label: "Amount", render: (g) => html`<span class="tnum">${g.pct}%</span> <span class="muted text-sm">every ${g.every}</span>` },
    { label: "Used", render: (g) => html`<span class="tnum">${g.used}% of ${g.pct}%</span>` },
    { label: "Action", align: "right", render: (g) => button({ label: "End gift", size: "sm", variant: "ghost-danger", action: "endGiftAsk", attrs: `data-id="${g.account.id}" data-to="${g.to}"` }) },
  ], rows: gifts }) : emptyState({ icon: "share", title: "No gifts", body: "Nobody is giving tokens right now." }) })}</div>`;
}

const isLogin = (a) => a.plan !== "metered";
/** A shared sign-in (design D30): KeyConnect renews it; when that fails, a realm admin signs in again. */
const sharedLoginBody = (a) => html`${a.status === "refresh_failing" ? alert({ tone: "danger", title: "Signed out", body: `${PROVIDERS[a.provider].name} ended the sign-in at ${a.failingSince}. No group can use it until a realm admin signs in again.` }) : ""}
  ${kv([["Status", isExpired(a) ? badge("Signed out", "danger", "alert-circle") : accountStatus(a)], ["Managed by", `${person(a.managedBy).name}; any realm admin can sign in again`], ["Sign-in", a.status === "refresh_failing" ? `last renewed ${a.renewed}` : `renews by itself, last ${a.renewed}`], ["Tried", "after own accounts and the group's spare tokens"]])}
  <h3 class="text-sm">Limit windows</h3>${windowsCell(a)}
  ${capEditor(a)}`;
const sharedBody = (a) => isLogin(a) ? sharedLoginBody(a) : html`${kv([["Status", accountStatus(a)], ["Key", `ends ${a.keyEnd}, stored encrypted`], ["Price", a.price ? `$${a.price.in.toFixed(2)} in, $${a.price.out.toFixed(2)} out per 1M tokens` : "from the price list"], ["Weekly budget", `$${a.budget}, $${a.spent7d.toFixed(2)} spent`], ["Tried", "after own accounts and the group's spare tokens"]])}
  ${capEditor(a)}`;
// Per-group cap editor (task 8.2a, design D18): mocked for the user's approval, built in a later change. A cap is a share
// of the weekly budget; none saved = the even split. A cap can't go below what the group spent this week.
const money = (v) => `$${Number.isInteger(+v.toFixed(2)) ? v.toFixed(0) : v.toFixed(2)}`;
/** What a cap is a share of: the weekly budget in dollars, or the plan's weekly limit in percent (a sign-in). */
const amount = (a, pct) => (isLogin(a) ? "" : `${money((a.budget * pct) / 100)} a week`);
const spent = (a, g) => (isLogin(a) ? `${a.groupSpent[g] || 0}%` : money(a.groupSpent[g] || 0));
const evenCaps = () => Object.fromEntries(GROUPS.map((g) => [g.name, String(Math.floor(10000 / GROUPS.length) / 100)]));
const savedCaps = (a) => (a.groupCap ? Object.fromEntries(Object.entries(a.groupCap).map(([g, v]) => [g, String(v)])) : evenCaps());
const capDraft = (a) => S.caps[a.id] || savedCaps(a);
const capMin = (a, g) => Math.ceil(((a.groupSpent[g] || 0) / (isLogin(a) ? 100 : a.budget)) * 100);
const capErr = (a, g, v) => {
  const n = Number(v), min = capMin(a, g);
  if (v === "" || !Number.isFinite(n) || n < 0 || n > 100) return "Enter a percent from 0 to 100.";
  return n < min ? `${g} has ${isLogin(a) ? "used" : "spent"} ${spent(a, g)} this week, so its cap can't go below ${min}%${isLogin(a) ? "" : ` (${money((a.budget * min) / 100)})`}.` : "";
};
const sameCaps = (x, y) => Object.keys(x).every((g) => Number(x[g]) === Number(y[g]));
function capEditor(a) {
  const d = capDraft(a), even = evenCaps(), isEven = sameCaps(d, even), dirty = !sameCaps(d, savedCaps(a));
  const errs = Object.fromEntries(Object.keys(d).map((g) => [g, capErr(a, g, d[g])]));
  const capCell = (g) => html`<div class="cap-cell"><span class="row cap-in"><input class="input tnum cap-input" id="cap-${g}" type="text" inputmode="decimal" autocomplete="off" value="${d[g]}"
      aria-label="${g}'s weekly cap, percent of the ${isLogin(a) ? "limit" : "budget"}" data-input="capInput" data-id="${a.id}" data-g="${g}" ${errs[g] ? html`aria-invalid="true" aria-describedby="cap-${g}-err"` : ""}><span class="muted">%</span>
      <span class="muted text-sm tnum">${errs[g] ? "" : amount(a, Number(d[g]))}</span></span>
    ${errs[g] ? html`<span class="error-text" id="cap-${g}-err">${icon("alert-circle", "icon-sm")}${errs[g]}</span>` : ""}</div>`;
  return html`<section class="stack" aria-labelledby="h-caps"><h3 id="h-caps" class="text-sm">Each group's cap this week</h3>
    <div class="cap-head"><p class="muted text-sm">${isEven ? `Even split: each group may use ${even[GROUPS[0].name]}% ${isLogin(a) ? "of the weekly limit." : `(${money((a.budget * Number(even[GROUPS[0].name])) / 100)}) a week.`}` : `Custom caps. Each is a share of the weekly ${isLogin(a) ? "limit" : "budget"}.`}
      Caps may add up to more than 100%; all groups together still stop at ${isLogin(a) ? "the plan's own limit" : `${money(a.budget)} a week`}.</p>
      ${isEven ? "" : button({ label: "Reset to even split", title: "Every group gets the same share again", size: "sm", variant: "ghost", action: "capEven", attrs: `data-id="${a.id}"` })}</div>
    ${table({ caption: "Group caps", columns: [
      { label: "Group", render: (g) => g },
      { label: "Cap a week", render: capCell },
      { label: isLogin(a) ? "Used this week" : "Spent this week", align: "right", render: (g) => html`<span class="tnum">${spent(a, g)}</span>` },
    ], rows: Object.keys(d) })}
    ${dirty ? html`<div class="savebar" role="region" aria-label="Unsaved changes"><span class="dirty">${icon("alert-circle", "icon-sm")}Unsaved changes to the group caps</span>
      <div class="row">${button({ label: "Discard", variant: "ghost", action: "capDiscard", attrs: `data-id="${a.id}"` })}${button({ label: "Save", variant: "primary", action: "capSave", disabled: Object.values(errs).some(Boolean), attrs: `data-id="${a.id}"` })}</div></div>` : ""}
  </section>`;
}
/** Whose account: a person, a group account (D24: no owner, its group, who manages it) or a shared provider (D18). */
const whose = (a) => (a.shared ? "Shared with all groups" : a.groupAccount ? `Group account · ${a.group}${a.managedBy ? ` · managed by ${person(a.managedBy).name}` : ""}` : `${person(a.owner).name} · ${a.group}`);
const pauseBtn = (a) => (a.status === "admin_disabled" ? button({ label: "Resume", variant: "primary", action: "resume", attrs: `data-id="${a.id}"` }) : button({ label: "Pause for everyone", action: "pause", attrs: `data-id="${a.id}"` }));
const disconnectBtn = (a) => button({ label: "Disconnect", variant: "ghost-danger", action: "gaDisconnect", attrs: `data-id="${a.id}"` });
// A group account: realm admins pause, resume and disconnect it here; connecting, renaming and signing in again stay
// with its group admins in the web client (My group, Group accounts), so there is no add button on this page.
const groupDrawer = (a) => drawer({ title: a.name, sub: `${PROVIDERS[a.provider].name} · ${a.tier} · ${whose(a)}`, body: html`
  ${kv([["Status", accountStatus(a)], ["Plan", a.plan.replace("_", " ")], ["Belongs to", `${a.group}, as a group account`], ["Managed by", a.managedBy ? person(a.managedBy).name : "no one now"],
    ["Used by", `${a.group}'s spare tokens only`], ["Others stop at", `${a.limit}%`], ["Limit that runs out first", binding(a).resetIn == null ? "none" : `${binding(a).name}, resets in ${duration(binding(a).resetIn)}`]])}
  <h3 class="text-sm">Limit windows</h3>${windowsCell(a)}
  <p class="muted text-sm">A group admin of ${a.group} connects, renames and signs in again to group accounts in the web client (My group, Group accounts).</p>`,
  foot: html`${pauseBtn(a)}${disconnectBtn(a)}` });
const detailDrawer = (a) => () => a.groupAccount ? groupDrawer(a) : drawer({ title: a.name, sub: a.shared ? `${PROVIDERS[a.provider].name} · ${a.tier} · shared with all groups` : `${PROVIDERS[a.provider].name} · ${a.tier} · ${person(a.owner).name} · ${a.group}`, body: a.shared ? sharedBody(a) : html`
  ${kv([["Status", accountStatus(a)], ["Plan", a.plan.replace("_", " ")], ["Sharing", a.sharing ? "Group may use it" : "Owner only"], ["Others stop at", a.limit == null ? "on / off" : `${a.limit}%`],
    ["Give away what I won't use", a.leftovers ? "On" : "Off"], ["Limit that runs out first", binding(a).resetIn == null ? "none" : `${binding(a).name}, resets in ${duration(binding(a).resetIn)}`], ["Ongoing conversations", a.pins], ["Requests running now", a.inflight]])}
  <h3 class="text-sm">Limit windows</h3>${windowsCell(a)}
  <h3 class="text-sm">Gifts</h3>${a.gifts.length ? a.gifts.map((g) => html`<div class="text-sm">${person(g.to).name} · ${g.pct}% every ${g.every} · ${g.used}% used · approved ${g.approved}</div>`) : html`<p class="muted text-sm">No gifts.</p>`}
  <h3 class="text-sm">Cooldowns and refusals</h3>${a.status === "refresh_failing" ? alert({ tone: "warn", body: `Token refresh failing since ${a.failingSince}. Closed to others; Priya keeps being retried.` }) : html`<p class="muted text-sm">None.</p>`}`,
  foot: a.shared && isLogin(a) ? html`${a.status === "refresh_failing" ? button({ label: "Sign in again", variant: "primary", action: "sharedRelogin", attrs: `data-id="${a.id}"` }) : ""}${pauseBtn(a)}${disconnectBtn(a)}` : a.shared ? html`${pauseBtn(a)}${disconnectBtn(a)}` : pauseBtn(a) });

// One collapsible panel per provider. The header button toggles; Pause/Resume stays a separate button. A collapsed
// panel keeps the summary line and flags accounts that need attention, so nothing urgent hides behind the fold.
const provPanel = (p, body, accts) => {
  const h = providerHead(p), open = !S.provClosed.has(p), id = `prov-${p}`;
  const attention = accts.filter((a) => a.status !== "active" && !isExpired(a)).length, out = accts.filter(isExpired);
  return html`<section class="panel prov-panel" aria-labelledby="${id}-h">
    <header class="panel-head prov-head"><h3 id="${id}-h"><button class="prov-toggle" data-action="provToggle" data-id="${p}" aria-expanded="${String(open)}" aria-controls="${id}-body">${icon("chevron-right", "icon-sm prov-chev")}${providerMark(p, PROVIDERS[p].short)}<span>${h.title}</span></button></h3>
      <div class="panel-sub">${h.sub}${!open && attention ? html` · <b class="text-warn">${attention} need${attention === 1 ? "s" : ""} attention</b>` : ""}${!open && out.length ? html` · <b class="text-danger">${out.length === 1 ? out[0].name : out.length} signed out</b>` : ""}</div>
      <div class="row prov-actions">${h.actions}</div></header>
    <div class="panel-body flush" id="${id}-body" ${open ? "" : "hidden"}>${body}<p class="prov-stats">${h.stats}</p></div></section>`;
};

// ---------------------------------------------------------------- 3. groups and rules
const grpForm = () => { const f = S.grp.form; return modal({ title: f.mode === "new" ? "New group" : `Rename ${S.grp.sel}`, body: html`
  ${field({ id: "grp-name", label: "Group name", error: f.err, control: input({ id: "grp-name", value: f.name, invalid: !!f.err, attrs: 'data-input="grpName" autocomplete="off"' }) })}
  ${f.mode === "new" ? html`<p class="muted text-sm">It starts with the default limits and no members. Then appoint a group admin and share an invite link, or place people on the People page.</p>` : html`<p class="muted text-sm">Members, accounts, keys, gifts and usage history stay with the group.</p>`}`,
  foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: f.mode === "new" ? "Create group" : "Rename", variant: "primary", action: "grpSave" })}` }); };
const draft = () => S.grp.draft || (S.grp.draft = structuredClone(RULES[S.grp.sel]));
function clampPlan(name, d) {
  const out = [];
  for (const a of ACCOUNTS.filter((x) => x.group === name && x.limit != null && x.plan !== "metered" && !x.groupAccount)) { // group accounts: never clamped (D24)
    const prov = d.providerHighestLimit[a.provider];
    const max = Math.min(d.highestLimit, prov ?? 100);
    let lim = a.limit;
    if (lim > max) { out.push({ what: `${person(a.owner).name}'s ${a.name} limit`, b: `${lim}%`, a: `${max}%` }); lim = max; }
    const gifts = [...a.gifts].reverse(); // newest first
    let sum = a.gifts.reduce((s, g) => s + Math.min(g.pct, d.biggestGift), 0);
    for (const g of a.gifts) if (g.pct > d.biggestGift) out.push({ what: `${person(g.to).name}'s gift on ${a.name}`, b: `${g.pct}%`, a: `${d.biggestGift}%` });
    for (const g of gifts) { if (sum <= lim) break; const cut = Math.min(Math.ceil((sum - lim) / 5) * 5, g.pct); sum -= cut; out.push({ what: `${person(g.to).name}'s gift on ${a.name}`, b: `${g.pct}%`, a: g.pct - cut < 5 ? "ends" : `${g.pct - cut}%` }); }
  }
  return out;
}
function firstRun() {
  const f = S.first;
  return html`<div class="first-run">${panel({ body: html`<div class="stack">
    <div><h1>Welcome to KeyConnect</h1><p class="muted">One step before anyone can use it: create the first group. You join it, and then add people to it.</p></div>
    ${field({ id: "fr-name", label: "Group name", hint: "For example your team's name. You can rename it later.", error: f.err, control: input({ id: "fr-name", value: f.name, placeholder: "team", invalid: !!f.err, attrs: 'data-input="firstName" autocomplete="off"' }) })}
    <div class="row">${button({ label: "Create group", variant: "primary", action: "firstCreate" })}</div></div>` })}</div>`;
}

function groupsPage() {
  if (!GROUPS.length) return firstRun();
  const name = S.grp.sel, d = draft(), saved = RULES[name];
  const dirty = JSON.stringify(d) !== JSON.stringify(saved);
  const members = PEOPLE.filter((p) => p.home === name);
  const askOnly = PEOPLE.filter((p) => p.askOnly.includes(name));
  const links = INVITE_LINKS.filter((l) => l.group === name);
  const admins = members.filter((p) => p.roles.includes("group-admin"));
  const candidates = members.filter((p) => !p.roles.includes("group-admin"));
  const pct = (from, to) => Array.from({ length: (to - from) / 5 + 1 }, (_, i) => from + i * 5);
  const sel = (key, opts, label, fmt = (v) => `${v}%`) => html`<select class="select" id="r-${key}" aria-label="${label}" data-change="rule" data-key="${key}">${opts.map((v) => html`<option value="${v}" ${v === d[key] ? "selected" : ""}>${fmt(v)}</option>`)}</select>`;
  const row = (label, hint, control) => html`<div class="set-row"><div><div class="set-label">${label}</div>${hint ? html`<div class="muted text-xs">${hint}</div>` : ""}</div><div>${control}</div></div>`;
  const order = d.spareOrder || REALM_DEFAULT_ORDER;
  const orderBad = order.filter((e) => !d.sortKeys.includes(e.key));
  const keyLabel = (k) => (k === "owner" ? "Try first" : KEY_INFO[k].label);
  return html`<div class="grp-page"><div class="page-head"><div><h1>Groups</h1><p>What each group may share, and who runs it.</p></div></div>
  <div class="grp-tabs"><div class="grp-tablist" role="tablist" aria-label="Groups">${GROUPS.map((g) => html`<button class="tab" role="tab" aria-selected="${String(g.name === name)}" data-action="pickGroup" data-value="${g.name}">${g.name}</button>`)}</div>
    ${button({ icon: "plus", size: "sm", variant: "ghost", title: "New group", action: "grpNew", attrs: 'data-grp-add' })}</div>
  <div class="grp-detail">
  <div class="grp-head"><div class="grp-title"><h2>${name}</h2><span class="muted text-sm">${members.length} ${members.length === 1 ? "member" : "members"}${askOnly.length ? ` · ${askOnly.length} from other groups can ask` : ""} · ${admins.length ? `group admin ${admins.map((p) => p.name).join(", ")}` : "no group admin yet"}</span></div>
    <div class="grp-actions">${button({ label: "Rename", size: "sm", variant: "ghost", action: "grpRename" })}${button({ label: "Delete group", size: "sm", variant: "ghost-danger", action: "grpDelete" })}</div></div>
  <div class="settings">
    <section aria-labelledby="h-bounds"><h2 id="h-bounds" class="set-title">Sharing limits</h2><p class="muted text-sm">Account owners and the group admin choose within these. They protect owners, so only you set them.</p>
      ${row("Highest share", "Owners can't let others use more of an account than this", sel("highestLimit", pct(10, 100), "Highest share"))}
      ${row("Highest share for Claude accounts", "A lower limit for one provider", html`<select class="select" id="r-prov" aria-label="Highest share for Claude accounts" data-change="ruleProv">${[["", "Same as above"], ...pct(10, d.highestLimit).map((v) => [v, `${v}%`])].map(([v, l]) => html`<option value="${v}" ${String(v) === String(d.providerHighestLimit.anthropic ?? "") ? "selected" : ""}>${l}</option>`)}</select>`)}
      ${row("Biggest gift", "The most one person can give another", sel("biggestGift", pct(5, d.highestLimit), "Biggest gift"))}
      ${row("Safety margin for leftovers", "Kept back when an owner gives away what they won't use", sel("leftoverMargin", pct(0, 50), "Safety margin for leftovers"))}
      ${row("Asks expire after", "An unanswered ask for tokens lapses", sel("askExpiryDays", Array.from({ length: 30 }, (_, i) => i + 1), "Asks expire after", (v) => `${v} ${v === 1 ? "day" : "days"}`))}
      ${row("Members can move the group's spare tokens in their queue", "For example to use the group's leftovers before their own accounts. Off: the spare tokens are always tried last", html`<label class="switch" for="r-spareMovable"><input type="checkbox" role="switch" id="r-spareMovable" data-change="ruleMovable" ${d.spareMovable !== false ? "checked" : ""}><span class="sr-only">Members can move the group's spare tokens in their queue</span></label>`)}
    </section>
    <section aria-labelledby="h-order"><h2 id="h-order" class="set-title">Whose quota is used first</h2>
      <p class="muted text-sm">The group admin decides this for the group. Now: <b class="text-strong">${orderSentence(order)}</b>${d.spareOrder ? " (set by the group admin)" : " (the default)"}.</p>
      <div class="set-sub">Options the group admin may use</div>
      <fieldset class="chips mt-2"><legend class="sr-only">Options the group admin may use</legend>${ALL_KEYS.map((k) => html`<label class="chip-toggle" for="sk-${k}"><input type="checkbox" id="sk-${k}" data-change="sortKey" data-key="${k}" ${d.sortKeys.includes(k) ? "checked" : ""}><span>${keyLabel(k)}</span></label>`)}</fieldset>
      ${orderBad.length ? html`<div class="mt-3">${alert({ tone: "danger", title: "Can't save", body: html`The group's current order uses ${orderBad.map((e) => keyLabel(e.key)).join(", ")}. Keep it allowed, or reset the order to the default.` })}</div>` : ""}
      ${d.spareOrder ? html`<div class="mt-3">${button({ label: "Reset the group's order to the default", size: "sm", variant: "ghost", action: "resetGroupOrder" })}</div>` : ""}
    </section>
    <section aria-labelledby="h-admins"><h2 id="h-admins" class="set-title">Group admins</h2><p class="muted text-sm">They manage ${name}'s members, invitations, whose quota is used first and the default share, in the web client.</p>
      ${admins.length ? admins.map((p) => html`<div class="set-row"><div class="row">${avatar(p.name, true)}<span>${p.name}</span></div>${button({ label: "Remove", size: "sm", variant: "ghost-danger", action: "rmAdmin", attrs: `data-id="${p.id}"` })}</div>`) : html`<p class="oe-empty mt-2">No group admin. Only you can change this group's settings.</p>`}
      ${candidates.length ? html`<div class="set-row"><div class="grow">${select({ id: "new-admin", label: "Member to appoint", options: candidates.map((p) => [p.id, p.name]) })}</div>${button({ label: "Appoint", icon: "plus", size: "sm", action: "addAdmin" })}</div>` : ""}
    </section>
    <section aria-labelledby="h-links"><h2 id="h-links" class="set-title">Invite links</h2><p class="muted text-sm">Made by the group admin in the web client. Revoke one that leaked. Links can last at most ${REALM_INVITE_MAX_DAYS} days.</p>
      ${links.length ? html`<ul class="plain-list members mt-2">${links.map((l) => html`<li><span class="row"><span class="cell-main"><span>Link by ${person(l.by).name}</span><small>${l.expires} · used ${l.uses}${l.max ? ` of ${l.max}` : ""}</small></span></span>
        ${l.status === "live" ? button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "linkRevokeAdmin", attrs: `data-id="${l.id}"` }) : badge(l.status === "revoked" ? "Revoked" : "Expired")}</li>`)}</ul>` : html`<p class="muted text-sm mt-2">No invite links.</p>`}
    </section>
    <section aria-labelledby="h-members"><h2 id="h-members" class="set-title">Members</h2><p class="muted text-sm">${members.length} in ${name}${askOnly.length ? `, ${askOnly.length} from other groups who can ask for tokens` : ""}.</p>
      <ul class="plain-list members mt-2">${members.map((p) => html`<li><span class="row">${avatar(p.name, true)}<span class="cell-main"><span>${p.name}</span><small>${p.email}</small></span></span>${p.roles.includes("group-admin") ? badge("Group admin", "outline") : p.roles.includes("admin") ? badge("Realm admin", "accent") : quiet("Member", false)}</li>`)}
        ${askOnly.map((p) => html`<li><span class="row">${avatar(p.name, true)}<span class="cell-main"><span>${p.name}</span><small>member of ${p.home}, can ask for tokens here</small></span></span>${badge("Can ask", "outline")}</li>`)}</ul>
    </section>
  </div>
  ${dirty ? html`<div class="savebar" role="region" aria-label="Unsaved changes"><span class="dirty">${icon("alert-circle", "icon-sm")}Unsaved changes to ${name}</span>
    <div class="row">${button({ label: "Discard", variant: "ghost", action: "discard" })}${button({ label: "Save", variant: "primary", action: "saveRules", disabled: orderBad.length > 0 })}</div></div>` : ""}
  </div></div>`;
}

// ---------------------------------------------------------------- 4. audit log
function auditPage() {
  const f = S.audit;
  const sources = [...new Set(AUDIT.map((e) => e.source))];
  const inRange = (t) => f.when === "all" || (f.when === "today" ? /^(Today|Just now)/.test(t) : f.when === "week" ? /^(Today|Just now|Mon|Tue|Wed|Thu|Fri|Sat|Sun)/.test(t) : true);
  const outcome = (e) => e.outcome || "done";
  const rows = AUDIT.filter((e) => (f.group === "all" || e.group === f.group) && (f.source === "all" || e.source === f.source) && (f.outcome === "all" || outcome(e) === f.outcome) && inRange(e.t) && (!f.q || `${e.actor} ${e.subject} ${e.action}`.toLowerCase().includes(f.q.toLowerCase())));
  return html`<div class="page-head"><div><h1>Audit log</h1><p>Every change and refused attempt, kept for one year.</p></div></div>
  <div class="toolbar-row">
    ${field({ id: "a-q", label: "Search", control: input({ id: "a-q", value: f.q, placeholder: "person, account or action", attrs: 'data-input="auditQ"' }) })}
    ${field({ id: "a-group", label: "Group", control: html`<select class="select" id="a-group" data-change="auditFilter" data-key="group">${[["all", "All groups"], ...GROUPS.map((g) => [g.name, g.name])].map(([v, l]) => html`<option value="${v}" ${v === f.group ? "selected" : ""}>${l}</option>`)}</select>` })}
    ${field({ id: "a-source", label: "Source", control: html`<select class="select" id="a-source" data-change="auditFilter" data-key="source">${[["all", "Any source"], ...sources.map((s) => [s, s])].map(([v, l]) => html`<option value="${v}" ${v === f.source ? "selected" : ""}>${l}</option>`)}</select>` })}
    ${field({ id: "a-when", label: "Time", control: html`<select class="select" id="a-when" data-change="auditFilter" data-key="when">${[["all", "Any time"], ["today", "Today"], ["week", "Last 7 days"]].map(([v, l]) => html`<option value="${v}" ${v === f.when ? "selected" : ""}>${l}</option>`)}</select>` })}
    ${field({ id: "a-outcome", label: "Outcome", control: html`<select class="select" id="a-outcome" data-change="auditFilter" data-key="outcome">${[["all", "Any outcome"], ["done", "Done"], ["refused", "Refused"]].map(([v, l]) => html`<option value="${v}" ${v === f.outcome ? "selected" : ""}>${l}</option>`)}</select>` })}
  </div>
  ${panel({ flush: true, body: table({ caption: "Audit events", columns: [
    { label: "When", render: (e) => html`<span class="nowrap text-sm">${e.t}</span>` },
    { label: "Who", render: (e) => html`<div class="cell-main"><span>${e.actor[0].toUpperCase() + e.actor.slice(1)}</span><small>via ${e.source}</small></div>` },
    { label: "What", render: (e) => html`<div class="cell-main"><span>${e.action}${outcome(e) === "refused" ? html` ${badge("Refused", "danger", "circle-x")}` : ""}</span><small>${e.subject} · ${e.group}</small></div>` },
    { label: "Change", render: (e) => html`<span class="change">${e.before ? html`<span class="b">${e.before}</span>` : ""}<span class="a">${e.before ? icon("arrow-right", "icon-sm") : ""}${e.after || "removed"}</span></span>` },
  ], rows, empty: emptyState({ icon: "history", title: "No events match", body: "Widen the filters." }) }) })}`;
}

// ---------------------------------------------------------------- actions
const audit = (action, subject, before, after, group) => AUDIT.unshift({ t: "Just now", actor: S.auth.user ? `admin ${S.auth.user}` : "Ben Okafor", source: "LiteLLM plugin", group, action, subject, before, after });
const acct = (el) => ACCOUNTS.find((a) => a.id === el.dataset.id);
mount(view, {
  tab: (el) => { S.tab = el.dataset.value; if (el.dataset.group) { S.grp.sel = el.dataset.group; S.grp.draft = null; }
    history.replaceState(null, "", `#${S.tab}`); render(); seeCurrent();
    const to = el.dataset.focus && document.getElementById(el.dataset.focus);
    if (to) { to.scrollIntoView({ block: "start" }); to.setAttribute("tabindex", "-1"); to.focus({ preventScroll: true }); } else document.getElementById("main")?.scrollTo(0, 0); },
  poolFilter: (el) => { S.pool[el.dataset.key] = el.value; render(); },
  poolDetail: (el) => { delete S.caps[el.dataset.id]; openOverlay(detailDrawer(acct(el))); },
  capInput: (el) => { const a = acct(el); S.caps[a.id] = { ...capDraft(a), [el.dataset.g]: el.value }; refreshOverlay(detailDrawer(a)); },
  capEven: (el) => { const a = acct(el); S.caps[a.id] = evenCaps(); refreshOverlay(detailDrawer(a)); },
  capDiscard: (el) => { delete S.caps[el.dataset.id]; refreshOverlay(detailDrawer(acct(el))); },
  capSave: (el) => {
    const a = acct(el), d = capDraft(a), even = sameCaps(d, evenCaps());
    const words = (c) => (c ? Object.entries(c).map(([g, v]) => `${g} ${v}%`).join(", ") : "even split");
    const after = even ? null : Object.fromEntries(Object.entries(d).map(([g, v]) => [g, Number(v)]));
    audit("Shared caps changed", a.name, words(a.groupCap), words(after), "realm");
    a.groupCap = after; delete S.caps[a.id]; refreshOverlay(detailDrawer(a)); },
  pause: (el) => { const a = acct(el); openOverlay(() => modal({ title: `Pause ${a.name}?`, body: html`<p>${a.groupAccount ? `KeyConnect stops routing to ${a.group}'s group account ${a.name} at once, for everyone in ${a.group}. Its group admins see "Paused by an admin" and can't resume it.` : `KeyConnect stops routing to ${person(a.owner).name}'s ${a.name} at once, for everyone including ${person(a.owner).name}. The owner sees "Paused by an admin". Active gifts on it are skipped, not ended.`}</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Pause account", variant: "danger", action: "confirmPause", attrs: `data-id="${a.id}"` })}` })); },
  confirmPause: (el) => { const a = acct(el); a.status = "admin_disabled"; audit("Account paused", `${whose(a)} · ${a.name}`, "active", "paused by an admin", a.group); closeOverlay(); toast(`${a.name} is paused. ${a.groupAccount ? `${a.group}'s group admins see` : `${person(a.owner).name} sees`} "Paused by an admin".`); },
  resume: (el) => { const a = acct(el); a.status = "active"; audit("Account resumed", `${whose(a)} · ${a.name}`, "paused by an admin", "active", a.group); render(); toast(`${a.name} routes again.`); },
  gaDisconnect: (el) => { const a = acct(el); openOverlay(() => modal({ title: `Disconnect ${a.name}?`, body: html`<p>${a.shared ? `No group can use it any more; requests go to their next choice. KeyConnect deletes its ${isLogin(a) ? "sign-in" : "key"}. To use it again, add it again and set its caps.` : `${a.group}'s spare tokens stop using it at once, and KeyConnect deletes its sign-in or key. A group admin of ${a.group} can connect it again in the web client.`}</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Disconnect", variant: "danger", action: "gaDisconnectOk", attrs: `data-id="${a.id}"` })}` })); },
  gaDisconnectOk: (el) => { const i = ACCOUNTS.findIndex((x) => x.id === el.dataset.id), a = ACCOUNTS[i]; ACCOUNTS.splice(i, 1); audit("Account disconnected", `${whose(a)} · ${a.name}`, "connected", "disconnected", a.group); closeOverlay(); toast(`${a.name} is disconnected. ${a.shared ? "No group uses it any more." : `${a.group}'s spare tokens no longer use it.`}`); },
  linkRevokeAdmin: (el) => { const l = INVITE_LINKS.find((x) => x.id === el.dataset.id); l.status = "revoked"; l.expires = "revoked just now"; audit("Invite link revoked", l.id, "live", "revoked", l.group); render(); toast(`${person(l.by).name}'s link revoked. It stops working at once.`); },
  firstName: (el) => { S.first.name = el.value; },
  firstCreate: () => { const n = S.first.name.trim().toLowerCase();
    if (!/^[a-z0-9][a-z0-9 -]{1,30}$/.test(n)) { S.first.err = "Use 2 to 31 letters, digits, spaces or dashes."; render(); document.getElementById("fr-name")?.focus(); return; }
    GROUPS.push({ id: `g-${n}`, name: n, members: 1 }); RULES[n] = structuredClone(RULES.platform); delete RULES[n].spareOrder;
    const me = PEOPLE.find((p) => p.id === ME); me.home = n;
    audit("Group created", n, "", n, n); audit("Home group set", me.name, "", n, n);
    S.grp.sel = n; S.grp.draft = null; S.first = null; S.tab = "people"; history.replaceState(null, "", "?standalone#people"); render();
    document.querySelector('[data-action="addOpen"]')?.focus(); },
  grpNew: () => { S.grp.form = { mode: "new", name: "", err: "" }; openOverlay(grpForm); },
  grpRename: () => { S.grp.form = { mode: "rename", name: S.grp.sel, err: "" }; openOverlay(grpForm); },
  grpName: (el) => { S.grp.form.name = el.value.trim(); },
  grpSave: () => { const f = S.grp.form, n = (document.getElementById("grp-name")?.value || "").trim().toLowerCase();
    if (!/^[a-z0-9][a-z0-9 -]{1,30}$/.test(n)) { f.err = "Use 2 to 31 letters, digits, spaces or dashes."; f.name = n; return openOverlay(grpForm); }
    if (GROUPS.some((g) => g.name === n && !(f.mode === "rename" && n === S.grp.sel))) { f.err = `A group named ${n} already exists.`; f.name = n; return openOverlay(grpForm); }
    if (f.mode === "new") { GROUPS.push({ id: `g-${n}`, name: n, members: 0 }); RULES[n] = structuredClone(RULES[GROUPS[0].name]); delete RULES[n].spareOrder; audit("Group created", n, "", n, n); toast(`${n} created. Its LiteLLM team is ready.`); }
    else { const old = S.grp.sel; GROUPS.find((g) => g.name === old).name = n; RULES[n] = RULES[old]; delete RULES[old]; PEOPLE.forEach((p) => { if (p.home === old) p.home = n; p.askOnly = p.askOnly.map((g) => (g === old ? n : g)); }); ACCOUNTS.forEach((a) => { if (a.group === old) a.group = n; }); audit("Group renamed", n, old, n, n); toast(`${old} is now ${n}. Members, accounts and keys are unchanged.`); }
    S.grp.sel = n; S.grp.draft = null; S.grp.form = null; closeOverlay(); },
  grpDelete: () => { const n = S.grp.sel, ms = PEOPLE.filter((p) => p.home === n), ac = ACCOUNTS.filter((a) => a.group === n);
    openOverlay(() => modal({ title: `Delete ${n}?`, body: html`<p>This takes effect at once:</p><ul class="effects"><li>${ms.length} ${ms.length === 1 ? "member loses" : "members lose"} access and ${ms.length === 1 ? "their keys stop" : "their keys stop"} working${ms.length ? `: ${ms.map((p) => p.name).join(", ")}` : ""}</li><li>${ac.length} ${ac.length === 1 ? "account pauses" : "accounts pause"} and ${ac.length === 1 ? "its" : "their"} gifts end; owners are notified</li><li>usage history is kept</li></ul>`,
      foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: `Delete ${n}`, variant: "danger", action: "grpDeleteOk" })}` })); },
  grpDeleteOk: () => { const n = S.grp.sel; GROUPS.splice(GROUPS.findIndex((g) => g.name === n), 1); PEOPLE.forEach((p) => { if (p.home === n) p.home = null; p.askOnly = p.askOnly.filter((g) => g !== n); }); ACCOUNTS.forEach((a) => { if (a.group === n) a.status = "admin_disabled"; });
    audit("Group deleted", n, n, "", n); S.grp.sel = GROUPS[0].name; S.grp.draft = null; closeOverlay(); toast(`${n} deleted.`); },
  provToggle: (el) => { const p = el.dataset.id; S.provClosed.has(p) ? S.provClosed.delete(p) : S.provClosed.add(p); render(); document.querySelector(`[data-action="provToggle"][data-id="${p}"]`)?.focus(); },
  provAll: (el) => { S.provClosed = el.dataset.open === "1" ? new Set() : new Set(Object.keys(PROVIDERS)); render(); },
  pickGroup: (el) => { S.grp.sel = el.dataset.value; S.grp.draft = null; render(); },
  rule: (el) => {
    const d = draft(); d[el.dataset.key] = Number(el.value);
    for (const k of ["defaultLimit", "biggestGift"]) d[k] = Math.min(d[k], d.highestLimit); // bounds follow the highest limit
    for (const p of Object.keys(d.providerHighestLimit)) d.providerHighestLimit[p] = Math.min(d.providerHighestLimit[p], d.highestLimit);
    render();
  },
  ruleMovable: (el) => { draft().spareMovable = el.checked; render(); },
  ruleProv: (el) => { const d = draft(); if (el.value) d.providerHighestLimit.anthropic = Number(el.value); else delete d.providerHighestLimit.anthropic; render(); },
  sortKey: (el) => { const d = draft(), k = el.dataset.key; d.sortKeys = el.checked ? [...d.sortKeys, k] : d.sortKeys.filter((x) => x !== k); render(); },
  discard: () => { S.grp.draft = null; render(); },
  resetGroupOrder: () => { draft().spareOrder = null; render(); },
  saveRules: () => {
    const name = S.grp.sel, d = draft(), clamps = clampPlan(name, d);
    const commit = () => {
      const before = RULES[name];
      const changed = Object.keys(d).filter((k) => JSON.stringify(d[k]) !== JSON.stringify(before[k]));
      changed.forEach((k) => audit("Sharing rule changed", `${name} · ${k}`, JSON.stringify(before[k]), JSON.stringify(d[k]), name));
      RULES[name] = structuredClone(d); S.grp.draft = null; closeOverlay();
      toast(`Rules for ${name} saved.${clamps.length ? ` ${clamps.length} clamp${clamps.length > 1 ? "s" : ""} applied and the people affected are notified.` : ""}`);
    };
    const spareLast = RULES[name].spareMovable !== false && d.spareMovable === false; // admin-plugin "Spare tokens movable switch"
    if (!clamps.length && !spareLast) return commit();
    S._commit = commit;
    const spareNote = spareLast ? html`<p>Every member of ${name} gets the group's spare tokens back at the end of their queue. Their other items keep their order.</p>` : "";
    openOverlay(() => modal({ title: clamps.length ? "Save and clamp?" : "Save the sharing limits?", body: html`${spareNote}${clamps.length ? html`<p>Lower bounds change stored values at the next sync. These people are notified and every clamp is audited.</p>
      ${table({ caption: "Clamps", columns: [{ label: "What", key: "what" }, { label: "Change", render: (c) => html`<span class="diff"><span class="b">${c.b}</span><span class="a">${c.a}</span></span>` }], rows: clamps })}` : ""}`,
      foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: clamps.length ? "Save and clamp" : "Save", variant: clamps.length ? "danger" : "primary", action: "commitRules" })}` }));
  },
  commitRules: () => S._commit(),
  addAdmin: () => { const id = document.getElementById("new-admin")?.value; const p = person(id); if (!p) return; p.roles.push("group-admin"); audit("Group admin appointed", `${p.name} · ${S.grp.sel}`, "member", "group admin", S.grp.sel); render(); toast(`${p.name} is now group admin of ${S.grp.sel}. "My group" appears in their web client.`); },
  rmAdmin: (el) => { const p = person(el.dataset.id); p.roles = p.roles.filter((r) => r !== "group-admin"); audit("Group admin removed", `${p.name} · ${S.grp.sel}`, "group admin", "member", S.grp.sel); render(); toast(`${p.name} is no longer a group admin.`); },
  auditFilter: (el) => { S.audit[el.dataset.key] = el.value; render(); },
  auditQ: (el) => { S.audit.q = el.value; render(); },
  ...pageActions,
  ...adminActions,
  ...sharedActions,
  noticeClose: () => { ACCOUNTS.filter(isExpired).forEach((a) => S.noticeGone.add(a.id)); render(); }, // a later one shows again
  noticeAll: () => { S.tab = "pool"; S.pool = { ...S.pool, group: "all", provider: "all", status: "signed_out" }; ACCOUNTS.filter(isExpired).forEach((a) => { S.provClosed.delete(a.provider); S.noticeGone.add(a.id); }); render(); document.getElementById("main").scrollTop = 0; },
  noticeShow: (el) => { const a = acct(el); S.tab = "pool"; S.provClosed.delete(a.provider); render(); openOverlay(detailDrawer(a)); },
  ...modelActions,
});

// Deep link: plugin.html#keys opens Keys (docs screenshots use this). LiteLLM itself loads the frame without a hash.
const fromHash = () => { const t = location.hash.slice(1); if (t && t !== S.tab && document.querySelector(`[data-value="${t}"]`)) { S.tab = t; render(); } seeCurrent(); };
addEventListener("hashchange", fromHash);
fromHash();
