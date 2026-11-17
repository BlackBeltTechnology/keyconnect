// KeyConnect desktop app mockup: background tray app. Popover from the tray icon with quick actions (accounts,
// share requests, grants), system notifications, a rerunnable setup wizard. No tool configuration: tools use
// the server API (web client "API access").
import { html, toString, cls } from "./html.js";
import * as D from "./data.js";

/* Theme preference: "system" (default) follows the OS light/dark setting (and "more contrast" → high contrast). */
const mqLight = matchMedia("(prefers-color-scheme: light)"), mqMore = matchMedia("(prefers-contrast: more)");
const resolveTheme = (pref) => (pref === "system" ? (mqMore.matches ? "contrast" : mqLight.matches ? "light" : "dark") : pref);

const state = {
  screen: "accounts", signin: "idle", step: 0, trayMenu: true, role: "admin", empty: false, osNote: true,
  theme: localStorage.getItem("kc-app-theme-pref") || "system",
  open: {}, sheet: null, toast: null, draft: {},
  accounts: structuredClone(D.accounts), incoming: structuredClone(D.incoming), outgoing: structuredClone(D.outgoing),
  policy: { ...D.policy }, chain: [...D.chain], fresh: null,
  prefs: { launchAtLogin: true, notify: true, nRequests: true, nAnswers: true, nLogin: true, nQuota: false },
};

/* ---------- helpers ---------- */
const icon = (n) => html`<svg class="icon" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const btn = ({ label, ic, kind = "", action, arg = "", title, disabled }) =>
  html`<button type="button" class="${cls("btn", kind, !label && "icon-only")}" data-action="${action}" data-arg="${arg}" ${title ? html`title="${title}" aria-label="${title}"` : ""} ${disabled ? "disabled" : ""}>${ic ? icon(ic) : ""}${label || ""}</button>`;
const acc = (id) => state.accounts.find((a) => a.id === id);
const mine = (a) => a.owner === D.me.id;
const binding = (a) => a.windows.reduce((m, w) => (w.used > m.used ? w : m), a.windows[0]);
const free = (a) => 100 - binding(a).used;
const given = (a) => a.share.gives.reduce((s, g) => s + g.pct, 0);
const room = (a) => Math.max(0, Math.min(state.policy.maxGift, a.share.limit - given(a)));
const grantee = (to) => D.users[to].name;
const myLeft = (a) => Math.max(0, Math.min(a.myShare.pct - a.myShare.used, free(a)));
const EVERY = { "5-hour": "every 5 hours", Weekly: "every week", Month: "every month", Daily: "every day" };
const every = (a) => EVERY[binding(a).label] || "every reset";
const sharingLine = (a) => {
  if (!a.share.open && !a.share.gives.length) return "Only you use it";
  const parts = [a.share.open ? `Group can use it up to ${a.share.limit}%` : "", ...a.share.gives.map((g) => `${D.first(g.to)} gets ${g.pct}%`)].filter(Boolean);
  return parts.join(" · ");
};

/** Who used this window (you amber, people you give to teal, rest of group stone) + where others stop. */
const split = (a, w) => {
  const s = w.split; const who = mine(a) ? "You" : D.first(a.owner);
  const items = [["owner", who, s.owner], ["grant", mine(a) ? "Your gifts" : "Gifts", s.grant], ["public", "Group", s.public]].filter((i) => i[2] > 0);
  const stop = a.share.open || a.share.gives.length ? a.share.limit : null;
  return html`<div class="bar" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${w.used}" aria-label="${a.name}: ${w.used}% of this ${w.label.toLowerCase()} window used${stop ? `, others stop at ${stop}%` : ""}">
      ${items.map(([k, , p]) => html`<i class="${k}" style="width:${p}%"></i>`)}${stop ? html`<span class="stop" style="left:${stop}%" title="Others stop here"></span>` : ""}</div>
    ${items.length ? html`<div class="key">${items.map(([k, l, p]) => html`<span><i class="${k}"></i>${l} <b>${p}%</b></span>`)}${stop ? html`<span><i class="stop-key"></i>Others stop at <b>${stop}%</b></span>` : ""}</div>` : ""}`;
};
const myBar = (a) => {
  const used = (a.myShare.used / a.myShare.pct) * 100;
  return html`<div class="bar" role="meter" aria-valuemin="0" aria-valuemax="${a.myShare.pct}" aria-valuenow="${a.myShare.used}" aria-label="Your tokens from ${a.name}">
    <i class="${used >= 90 ? "danger" : used >= 75 ? "warn" : "mine"}" style="width:${used}%"></i></div>`;
};

/* ---------- screens ---------- */
const STEPS = ["Server", "Sign in", "Notifications", "Background"];
function setup() {
  const st = state.step; const waiting = state.signin === "waiting";
  const sw = (k, label, sub) => html`<label class="row" style="padding:var(--space-2) 0"><span class="grow"><span style="display:block">${label}</span>${sub ? html`<span class="sub">${sub}</span>` : ""}</span><input type="checkbox" class="switch" ${state.prefs[k] ? "checked" : ""} data-action="pref" data-arg="${k}"></label>`;
  const body = [
    () => html`<h1>Connect to your server</h1><p class="muted">Easiest: on your team's KeyConnect website open <b>Desktop app</b> and click <b>Open in app</b>.</p>
      <label class="field"><span class="label">Or enter the server address</span><input class="input" placeholder="https://keyconnect.example.com" aria-label="Server address" autocomplete="url"></label>`,
    () => waiting ? html`<h1>Finish in your browser</h1><div class="spinner" role="status" aria-label="Waiting"></div><p class="muted">Your company sign-in (Keycloak) opened in the browser.</p>`
      : html`<h1>Sign in</h1><p class="muted">Opens your company sign-in (Keycloak) in the browser. The app never sees your password.</p>`,
    () => html`<h1>What should notify you?</h1><div class="card" style="padding:0 var(--space-3)">${sw("nRequests", "Someone asks you for tokens", "Say yes or no right in the notification")}${sw("nAnswers", "Someone answers your ask")}${sw("nLogin", "A login is about to expire", "One click to sign in again")}${sw("nQuota", "Tokens someone gives you are almost gone")}</div>`,
    () => html`<h1>Runs in the background</h1><p class="muted">KeyConnect lives in the menu bar (system tray on Windows and Linux). Click the icon for quick actions. Tools connect through <b>API access</b> on the website, not through this app.</p>
      <div class="card" style="padding:0 var(--space-3)">${sw("launchAtLogin", "Open at login")}</div>`,
  ][st]();
  const next = st === 1 ? (waiting ? null : btn({ label: "Sign in", ic: "login", kind: "primary", action: "signin" })) : btn({ label: st === 3 ? "Done" : "Continue", kind: "primary", action: "step", arg: st + 1 });
  return html`<div class="setup">
    <ol class="steps" aria-label="Setup steps">${STEPS.map((x, i) => html`<li class="${i < st ? "done" : i === st ? "now" : ""}" ${i === st ? html`aria-current="step"` : ""}><span>${i < st ? icon("check") : i + 1}</span>${x}</li>`)}</ol>
    <div class="setup-body">${body}</div>
    <div class="actions">${st > 0 && !waiting ? btn({ label: "Back", kind: "ghost", action: "step", arg: st - 1 }) : waiting ? btn({ label: "Cancel", kind: "ghost", action: "signin-cancel" }) : html`<span></span>`}${next || ""}</div>
  </div>`;
}

function head(title, back) {
  return html`<div class="app-head">
    ${back ? btn({ ic: "chevron-left", kind: "ghost", action: "go", arg: back, title: "Back" }) : html`<span class="mark">K</span>`}
    <h1>${title}</h1>
    ${back ? "" : btn({ ic: "settings", kind: "ghost", action: "go", arg: "settings", title: "Settings" })}
  </div>`;
}

function tabs() {
  const n = state.incoming.length;
  return html`<div class="tabs" role="tablist" aria-label="Sections">
    <button class="tab" role="tab" aria-selected="${state.screen === "accounts"}" data-action="go" data-arg="accounts">Accounts</button>
    <button class="tab" role="tab" aria-selected="${state.screen === "requests"}" data-action="go" data-arg="requests">Asks${n ? html`<span class="count" aria-label="${n} waiting">${n}</span>` : ""}</button>
  </div>`;
}

function ownRow(a) {
  const open = state.open[a.id]; const w = binding(a);
  const d = state.draft[a.id] || (state.draft[a.id] = { open: a.share.open, limit: a.share.limit, spare: a.share.spare });
  return html`<div class="card">
    <button class="row row-btn" data-action="toggle" data-arg="${a.id}" aria-expanded="${!!open}">
      <span class="logo" aria-hidden="true">${a.short}</span>
      <span class="grow"><span class="title" style="display:block">${a.name}</span>
        ${a.status === "needs_login" ? html`<span class="badge danger">${icon("alert-triangle")}Sign in again</span>` : html`<span class="sub">${sharingLine(a)}</span>`}</span>
      <span class="free"><b>${free(a)}%</b><span class="sub">left</span></span>
    </button>
    <div style="padding:0 var(--space-3) var(--space-3)">${split(a, w)}<p class="hint" style="margin-top:2px">New tokens in ${w.resetIn}</p></div>
    ${open ? html`<div class="expand">
      <label class="kv" style="align-items:center"><span style="color:var(--text)">Let my group use it</span><input type="checkbox" class="switch" ${d.open ? "checked" : ""} data-bind="open" data-arg="${a.id}"></label>
      ${d.open || a.share.gives.length ? html`<div class="field">
        <div class="kv"><label for="lim-${a.id}">Don't let others go over</label><span class="mid-pct" data-out="lim-${a.id}">${d.limit}%</span></div>
        <input type="range" id="lim-${a.id}" min="10" max="${state.policy.maxLimit}" step="5" value="${d.limit}" data-bind="limit" data-arg="${a.id}">
        <p class="say" data-out="say-${a.id}">Others can use your tokens until ${d.limit}% are used. The other ${100 - d.limit}% are always yours.</p></div>
      <label class="kv" style="align-items:flex-start;gap:var(--space-3)"><span><span style="color:var(--text);display:block">Give away what I won't use</span><span class="hint">Just before new tokens arrive, others can use what's left over. You couldn't use it anyway.</span></span><input type="checkbox" class="switch" ${d.spare ? "checked" : ""} data-bind="spare" data-arg="${a.id}"></label>` : html`<p class="hint">Only you can use it. Turn this on to let people in ${D.me.group} use some of your tokens.</p>`}
      ${a.share.gives.length ? html`<div class="field"><span class="label">You give</span>
        ${a.share.gives.map((g, i) => html`<div class="kv" style="align-items:center"><span style="color:var(--text)">${grantee(g.to)} · ${g.pct}% ${every(a)}</span>${btn({ label: "Stop", kind: "ghost sm", action: "revoke", arg: `${a.id}:${i}` })}</div>`)}</div>` : ""}
      <div class="actions">${btn({ label: "Disconnect", kind: "ghost sm danger-text", action: "toast", arg: `${a.name} disconnected (mockup)` })}${btn({ label: "Save", kind: "primary sm", action: "save-share", arg: a.id })}</div>
    </div>` : ""}
  </div>`;
}

function sharedRow(a) {
  const left = myLeft(a); const w = binding(a);
  return html`<div class="card"><div class="row" style="padding-bottom:0">
      <span class="logo" aria-hidden="true">${a.short}</span>
      <span class="grow"><span class="title" style="display:block">${a.name}</span><span class="sub">${D.first(a.owner)} gives you ${a.myShare.pct}% ${every(a)}</span></span>
      <span class="free"><b>${left}%</b><span class="sub">left for you</span></span></div>
    <div style="padding:0 var(--space-3) var(--space-3)">${myBar(a)}
      <div class="kv" style="font-size:var(--text-xs);align-items:center"><span>You used ${a.myShare.used}% · new tokens in ${w.resetIn}</span>${btn({ label: "Ask for more", kind: "ghost sm", action: "request", arg: a.id })}</div></div>
  </div>`;
}

function otherRow(a) {
  const pend = state.outgoing.find((o) => o.account === a.id && o.status === "pending");
  const who = D.first(a.owner);
  const scope = a.status === "needs_login" ? `${who} needs to sign in again` : a.share.open ? `Group can use it up to ${a.share.limit}%` : `Only ${who} uses it`;
  return html`<div class="card"><div class="row">
    <span class="logo" aria-hidden="true">${a.short}</span>
    <span class="grow"><span class="title" style="display:block">${a.name}</span><span class="sub">${D.users[a.owner].name} · ${scope}</span></span>
    ${pend ? html`<span class="badge accent">${icon("hourglass")}Asked for ${pend.pct}%</span>`
      : btn({ label: `Ask ${who}`, kind: "sm", action: "request", arg: a.id, disabled: a.status === "needs_login" })}
  </div></div>`;
}

function chainCard() {
  const row = (id, i) => { const a = acc(id); const gift = !mine(a); const n = state.chain.length;
    const sub = gift ? `${D.first(a.owner)} gives you ${a.myShare.pct}% ${every(a)} · ${a.myShare.ends ? `ends ${a.myShare.ends}` : "until stopped"}` : `Your account · ${free(a)}% left`;
    return html`<li class="${state.fresh === id ? "fresh" : ""}"><span class="n">${i + 1}</span><span class="logo" aria-hidden="true">${a.short}</span><span class="grow"><span class="title" style="display:block">${a.name}${state.fresh === id ? html` <span class="badge accent">New</span>` : ""}</span><span class="sub">${sub}</span></span>
      ${btn({ ic: "chevron-up", kind: "ghost sm", action: "chain-up", arg: i, title: `Move ${a.name} up`, disabled: i === 0 })}${btn({ ic: "chevron-down", kind: "ghost sm", action: "chain-down", arg: i, title: `Move ${a.name} down`, disabled: i === n - 1 })}</li>`; };
  return html`<div class="section"><div class="section-head"><h2>Your queue</h2></div>
    <div class="card chain"><p class="hint" style="padding:var(--space-3) var(--space-3) 0">KeyConnect uses number 1 first. When it runs out, it moves to the next. When someone says yes, their gift joins the end; when a gift ends, it leaves by itself.</p>
      <ol aria-label="Your queue">${state.chain.map(row)}
        <li class="last"><span class="n">${state.chain.length + 1}</span><span class="logo" aria-hidden="true">${icon("users")}</span><span class="grow"><span class="title" style="display:block">Group's spare tokens</span><span class="sub">Always last · shared accounts in ${D.me.group}</span></span></li></ol></div></div>`;
}

function accountsScreen() {
  if (state.empty) return html`<div class="empty">${icon("plug")}<p>No accounts yet. Connect a subscription you pay for, or ask someone in ${D.me.group} for some of their tokens.</p>${btn({ label: "Connect account", ic: "plus", kind: "primary", action: "connect" })}</div>`;
  const own = state.accounts.filter(mine), sh = state.accounts.filter((a) => !mine(a) && a.myShare), rest = state.accounts.filter((a) => !mine(a) && !a.myShare);
  return html`
    <div class="section"><div class="section-head"><h2>Your accounts</h2>${btn({ label: "Connect", ic: "plus", kind: "ghost sm", action: "connect" })}</div>${own.map(ownRow)}</div>
    <div class="section"><div class="section-head"><h2>People give you</h2></div>${sh.map(sharedRow)}</div>
    ${chainCard()}
    <div class="section"><div class="section-head"><h2>Ask someone in ${D.me.group}</h2></div>${rest.map(otherRow)}</div>`;
}

function incomingCard(r) {
  const a = acc(r.account); const max = room(a);
  const d = state.draft[r.id] || (state.draft[r.id] = { pct: Math.min(r.pct, max) });
  const ev = every(a);
  return html`<div class="card" style="padding:var(--space-3);display:grid;gap:var(--space-3)">
    <div class="row" style="padding:0;align-items:flex-start"><span class="avatar" aria-hidden="true">${D.initials(r.from)}</span>
      <span class="grow"><span class="title" style="display:block;white-space:normal">${D.first(r.from)} asks: can I get ${r.pct}% of your ${a.name} ${ev}?</span><span class="sub">${r.duration === "Until stopped" ? "Until you stop it" : `For ${r.duration}`} · ${r.ago}</span></span></div>
    ${r.note ? html`<p class="note">"${r.note}"</p>` : ""}
    <div class="field"><div class="kv"><label for="g-${r.id}">Give ${D.first(r.from)}</label><span class="mid-pct" data-out="g-${r.id}">${d.pct}%</span></div>
      <input type="range" id="g-${r.id}" min="5" max="${max}" step="5" value="${d.pct}" data-bind="grant" data-arg="${r.id}">
      <p class="hint">Fresh ${ev}. It comes out of the ${a.share.limit}% others may use, so your ${100 - a.share.limit}% stay yours.</p></div>
    <div class="actions">${btn({ label: "No thanks", kind: "sm", action: "decline", arg: r.id })}<button type="button" class="btn primary sm" data-action="grant" data-arg="${r.id}" data-out="gb-${r.id}">Yes, give ${d.pct}%</button></div>
  </div>`;
}

function requestsScreen() {
  const st = { pending: ["accent", "hourglass", "Waiting"], granted: ["ok", "circle-check", "Said yes"], declined: ["", "circle-x", "Said no"] };
  return html`
    <div class="section"><div class="section-head"><h2>People asking you</h2></div>
      ${state.incoming.length ? state.incoming.map(incomingCard) : html`<div class="card empty" style="padding:var(--space-4)">${icon("circle-check")}<p>Nobody is asking right now.</p></div>`}</div>
    <div class="section"><div class="section-head"><h2>You asked</h2></div>
      ${state.outgoing.length ? state.outgoing.map((o) => { const a = acc(o.account); const [tone, ic, label] = st[o.status];
        return html`<div class="card"><div class="row" style="align-items:flex-start"><span class="logo" aria-hidden="true">${a.short}</span>
          <span class="grow"><span class="title" style="display:block">${a.name}</span><span class="sub">${o.status === "granted" ? `${D.first(o.to)} gives you ${o.granted}% ${every(a)}` : `You asked ${D.first(o.to)} for ${o.pct}% ${every(a)}`} · ${o.ago}</span>
            ${o.reason ? html`<p class="sub" style="margin-top:var(--space-1)">"${o.reason}"</p>` : ""}</span>
          <span class="badge ${tone}">${icon(ic)}${label}</span></div></div>`; })
        : html`<p class="hint">You haven't asked anyone yet.</p>`}</div>`;
}

function settingsScreen() {
  const theme = (t, l) => html`<button type="button" aria-pressed="${state.theme === t}" data-action="theme" data-arg="${t}">${l}</button>`;
  return html`
    <div class="card"><div class="row"><span class="avatar" aria-hidden="true">BM</span><span class="grow"><span class="title" style="display:block">${D.me.name}</span><span class="sub">${D.me.email}</span></span></div>
      <div style="padding:0 var(--space-3) var(--space-3)" class="chips"><span class="badge">${D.me.group}</span>${state.role === "admin" ? html`<span class="badge accent">admin</span>` : ""}<span class="hint" style="margin-left:var(--space-1)">You see and share only inside your group</span></div></div>
    <div class="section"><div class="card">
      <div class="row"><span class="grow"><span class="title" style="display:block">API key and tool setup</span><span class="sub">Tools connect to the server directly. Keys and setup are on the website.</span></span><a class="btn sm" href="../web/#/api" target="_blank" rel="noopener">${icon("external-link")}Open</a></div></div></div>
    <div class="section"><div class="section-head"><h2>General</h2></div><div class="card">
      <label class="row"><span class="grow">Open at login</span><input type="checkbox" class="switch" ${state.prefs.launchAtLogin ? "checked" : ""} data-action="pref" data-arg="launchAtLogin"></label>
      <label class="row"><span class="grow">Notifications</span><input type="checkbox" class="switch" ${state.prefs.notify ? "checked" : ""} data-action="pref" data-arg="notify"></label>
      <button class="row row-btn" data-action="rerun"><span class="grow"><span class="title" style="display:block">Run setup again</span><span class="sub">Server, sign-in, notifications, open at login</span></span>${icon("chevron-right")}</button>
      <div class="row"><span class="grow" id="theme-l">Theme</span><div class="seg" role="group" aria-labelledby="theme-l" style="width:260px">${theme("system", "System")}${theme("light", "Light")}${theme("dark", "Dark")}${theme("contrast", "High contrast")}</div></div>
    </div></div>
    <div class="section"><div class="card">
      <div class="row"><span class="grow"><span class="title" style="display:block">Usage metrics</span><span class="sub">Your and your group's requests, tokens and costs, in the browser</span></span><a class="btn sm" href="../web/#/metrics" target="_blank" rel="noopener">${icon("external-link")}Open</a></div>
      ${state.role === "admin" ? html`<button class="row row-btn" data-action="go" data-arg="admin"><span class="grow"><span class="title" style="display:block">Admin</span><span class="sub">Sharing rules, groups, gateway updates</span></span>${icon("chevron-right")}</button>` : ""}
    </div></div>
    <div class="section actions" style="justify-content:space-between"><span class="hint">${D.server.url}</span>${btn({ label: "Sign out", ic: "logout", kind: "sm", action: "signout" })}</div>`;
}

function adminScreen() {
  const p = state.policy;
  return html`
    <div class="card" style="margin-bottom:var(--space-4)"><div class="row"><span class="grow"><span class="title" style="display:block">Gateway console</span><span class="sub">Accounts, models, usage, logs, keys and teams</span></span><a class="btn sm" href="${/^(localhost|127\.)/.test(location.hostname) ? "http://localhost:4055/ui/" : "https://gateway.keyconnect.example.com/ui/"}" target="_blank" rel="noopener">${icon("external-link")}Open</a></div></div>
    <div class="section" style="margin-top:0"><div class="section-head"><h2>Sharing rules</h2></div><div class="card" style="padding:var(--space-3);display:grid;gap:var(--space-4)">
      <div class="field"><div class="kv"><label for="max-lim">Owners can let others use up to</label><span class="num" data-out="max-lim">${p.maxLimit}%</span></div>
        <input type="range" id="max-lim" min="20" max="100" step="5" value="${p.maxLimit}" data-bind="policy" data-arg="maxLimit"><p class="hint">Every owner keeps at least ${100 - p.maxLimit}% for themselves.</p></div>
      <div class="field"><div class="kv"><label for="max-g">Biggest gift to one person</label><span class="num" data-out="max-g">${p.maxGift}%</span></div>
        <input type="range" id="max-g" min="5" max="60" step="5" value="${p.maxGift}" data-bind="policy" data-arg="maxGift"></div>
      <label class="kv" style="align-items:center"><span>Unanswered asks expire after</span><select class="input" style="width:110px;height:var(--control-h-sm)"><option>3 days</option><option selected>7 days</option><option>14 days</option></select></label>
    </div></div>
    <div class="section"><div class="section-head"><h2>Groups</h2></div><div class="card"><div class="row"><span class="grow"><span class="title" style="display:block">${D.groupCount} groups, ${Object.keys(D.users).length} people in ${D.me.group}</span><span class="sub">Each group is separate: people see and share only inside their own group. Groups and people are managed in Keycloak.</span></span>${btn({ label: "Keycloak", ic: "external-link", kind: "sm", action: "toast", arg: "Opens Keycloak admin (mockup)" })}</div></div></div>
    <div class="section"><div class="section-head"><h2>Gateway</h2></div><div class="card" style="padding:var(--space-3);display:grid;gap:var(--space-2)">
      <div class="kv"><span>Version</span><span class="num">${D.server.gateway}</span></div>
      <div class="kv"><span>Model list</span><span>${D.server.models} models · ${D.server.catalog.replace("Updated ", "")}</span></div>
      <div class="kv" style="align-items:center"><span>Update ${D.server.update}</span><span class="badge ok">${icon("circle-check")}Tests ${D.server.conformance}</span></div>
      <div class="actions">${btn({ label: `Apply ${D.server.update}`, ic: "download", kind: "primary sm", action: "toast", arg: `Updating gateway to ${D.server.update}, live traffic keeps flowing (mockup)` })}</div>
    </div></div>`;
}

/* ---------- sheets ---------- */
function sheet() {
  const s = state.sheet; if (!s) return "";
  let body;
  if (s.type === "request") {
    const a = acc(s.account); const d = s;
    body = html`<div class="sheet-head"><h2 id="sheet-t">Ask ${D.first(a.owner)} for tokens</h2>${btn({ ic: "x", kind: "ghost", action: "close", title: "Close" })}</div>
      <div class="row card"><span class="logo" aria-hidden="true">${a.short}</span><span class="grow"><span class="title" style="display:block">${a.name}</span><span class="sub">${D.users[a.owner].name} · ${free(a)}% left right now</span></span></div>
      <div class="field"><div class="kv" style="align-items:baseline"><label for="rq-pct">How much ${every(a)}?</label><span class="big-pct" data-out="rq-pct">${d.pct}%</span></div>
        <input type="range" id="rq-pct" min="5" max="${state.policy.maxGift}" step="5" value="${d.pct}" data-bind="req"></div>
      <div class="field"><span class="label" id="dur-l">For how long?</span><div class="seg" role="group" aria-labelledby="dur-l">${["1 day", "1 week", "Until stopped"].map((x) => html`<button type="button" aria-pressed="${d.duration === x}" data-action="duration" data-arg="${x}">${x}</button>`)}</div></div>
      <label class="field"><span class="label">Message for ${D.first(a.owner)} (optional)</span><textarea class="input" placeholder="What do you need it for?" data-bind="note"></textarea></label>
      <p class="hint">If ${D.first(a.owner)} says yes, you get this much fresh ${every(a)}. When it runs out, KeyConnect uses your next source.</p>
      <div class="actions">${btn({ label: "Cancel", kind: "ghost", action: "close" })}${btn({ label: "Send", kind: "primary", action: "send-request" })}</div>`;
  } else if (s.type === "connect") {
    const p = D.providers.find((x) => x.id === s.provider);
    body = html`<div class="sheet-head"><h2 id="sheet-t">${p ? `Connect ${p.name}` : "Connect an account"}</h2>${btn({ ic: "x", kind: "ghost", action: "close", title: "Close" })}</div>
      ${!p ? html`<p class="hint">Pick the subscription or API you own. You decide later how much others may use.</p>
          <div class="provider-pick">${D.providers.map((x) => html`<button type="button" data-action="pick" data-arg="${x.id}"><span class="logo" aria-hidden="true">${x.short}</span>${x.name}</button>`)}</div>`
        : p.how === "browser" ? html`<div class="empty" style="padding:var(--space-3)"><div class="spinner" role="status" aria-label="Waiting"></div><p>Sign in to ${p.name} in the browser window that just opened. KeyConnect stores the login on the server, never on this computer.</p></div>
          <div class="actions">${btn({ label: "Back", kind: "ghost", action: "pick", arg: "" })}${btn({ label: "Reopen browser", ic: "external-link", action: "toast", arg: "Browser reopened (mockup)" })}${btn({ label: "Done", kind: "primary", action: "connected" })}</div>`
        : p.how === "device" ? html`<p class="hint">Open github.com/login/device and enter this code:</p><div class="code" aria-label="Device code">K7QM-2XWD</div>
          <div class="actions">${btn({ label: "Back", kind: "ghost", action: "pick", arg: "" })}${btn({ label: "Copy and open", ic: "copy", action: "toast", arg: "Code copied, browser opened (mockup)" })}${btn({ label: "Done", kind: "primary", action: "connected" })}</div>`
        : html`<label class="field"><span class="label">Provider</span><select class="input"><option>OpenAI</option><option>Anthropic API</option><option>DeepSeek</option><option>OpenRouter</option><option>Mistral</option></select></label>
          <label class="field"><span class="label">API key</span><input class="input" type="password" placeholder="sk-..." autocomplete="off"></label>
          <p class="hint">For pay-per-token keys you share a dollar amount per week instead of a percentage.</p>
          <div class="actions">${btn({ label: "Back", kind: "ghost", action: "pick", arg: "" })}${btn({ label: "Connect", kind: "primary", action: "connected" })}</div>`}`;
  }
  return html`<div class="scrim" data-action="close"></div><div class="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-t">${body}</div>`;
}

/* ---------- shell ---------- */
function windowView() {
  if (state.screen === "setup") return html`<div class="window" role="application" aria-label="KeyConnect setup"><div class="titlebar"><span class="lights" aria-hidden="true"><i></i><i></i><i></i></span>KeyConnect setup</div>${setup()}</div>`;
  const main = { accounts: accountsScreen, requests: requestsScreen, settings: settingsScreen, admin: adminScreen }[state.screen]();
  const title = { settings: "Settings", admin: "Admin" }[state.screen];
  const back = { settings: "accounts", admin: "settings" }[state.screen];
  return html`<div class="window popover" role="application" aria-label="KeyConnect">
    ${head(title || "KeyConnect", back)}${title ? "" : tabs()}
    <main class="body" id="body">${main}</main>
    <div class="foot"><span class="dot" aria-hidden="true"></span><span>Connected</span><span class="faint">·</span><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${D.server.url}</span></div>
    ${sheet()}
    ${state.toast ? html`<div class="toast" role="status">${icon("circle-check")}${state.toast}</div>` : ""}
  </div>`;
}

function osNote() {
  const r = state.incoming[0];
  if (!state.osNote || !r || state.screen === "setup" || !state.prefs.notify || !state.prefs.nRequests) return "";
  return html`<div class="os-note" role="status"><span class="mark">K</span><div class="grow"><strong style="display:block">KeyConnect</strong>
    <span class="muted">${D.first(r.from)} wants tokens: can ${D.first(r.from) === "Kenji" || D.first(r.from) === "Tomás" ? "he" : "she"} get ${r.pct}% of your ${acc(r.account).name} ${every(acc(r.account))}?</span>
    <div class="actions" style="justify-content:flex-start;margin-top:var(--space-2)">${btn({ label: `Yes, give ${Math.min(r.pct, room(acc(r.account)))}%`, kind: "primary sm", action: "grant", arg: r.id })}${btn({ label: "Open", kind: "sm", action: "review" })}${btn({ label: "Later", kind: "ghost sm", action: "note-off" })}</div></div></div>`;
}

function yesNote() {
  const o = state.outgoing.find((x) => x.id === state.yesNote); if (!o) return "";
  const a = acc(o.account); const pos = state.chain.indexOf(a.id) + 1;
  return html`<div class="os-note" role="status"><span class="mark">K</span><div class="grow"><strong style="display:block">${D.first(o.to)} said yes</strong>
    <span class="muted">You get ${o.granted}% of ${a.name} ${every(a)}. It's number ${pos} in your queue.</span>
    <div class="actions" style="justify-content:flex-start;margin-top:var(--space-2)">${btn({ label: "Show queue", kind: "sm", action: "yes-off" })}${btn({ label: "OK", kind: "ghost sm", action: "yes-off" })}</div></div></div>`;
}

function a_try() {
  if (state.screen === "setup") return "";
  return html`<div class="try"><span class="faint">Mockup: try the queue</span><div class="row" style="padding:0;gap:var(--space-2)">${btn({ label: "Kenji says yes", ic: "circle-check", kind: "sm", action: "sim-yes" })}${btn({ label: "A gift ends", ic: "hourglass", kind: "sm", action: "sim-end" })}</div></div>`;
}

function trayMenu() {
  if (!state.trayMenu || state.screen === "setup") return "";
  const n = state.incoming.length;
  const item = (label, action, arg = "", extra = "") => html`<button type="button" role="menuitem" data-action="${action}" data-arg="${arg}">${label}${extra}</button>`;
  return html`<div class="tray-menu" role="menu" aria-label="Tray menu">
    ${item(`People asking you`, "go", "requests", n ? html`<span class="count">${n}</span>` : "")}
    ${item("Ask for tokens…", "go", "accounts")}${item("Connect an account…", "connect")}<hr>
    ${item("Open metrics", "toast", "Opens the website metrics (mockup)")}${item("API access", "toast", "Opens API access on the website (mockup)")}<hr>
    ${item("Settings…", "go", "settings")}${item("Quit KeyConnect", "toast", "Quit (mockup)")}</div>`;
}

function mockBar() {
  const sel = (id, label, opts, val) => html`<label><span class="sr-only">${label}</span><select data-mock="${id}" aria-label="${label}">${opts.map(([v, l]) => html`<option value="${v}" ${v === val ? "selected" : ""}>${l}</option>`)}</select></label>`;
  return html`<div class="mock-bar"><b>Mockup</b>
    ${sel("screen", "Screen", [["setup", "Setup wizard"], ["accounts", "Accounts"], ["requests", "Asks"], ["settings", "Settings"], ["admin", "Admin"]], state.screen)}
    ${sel("role", "Role", [["user", "Member"], ["admin", "Admin"]], state.role)}
    ${sel("empty", "Data", [["0", "With data"], ["1", "New user"]], state.empty ? "1" : "0")}
    ${sel("theme", "Theme", [["system", "System theme"], ["light", "Light"], ["dark", "Dark"], ["contrast", "High contrast"]], state.theme)}
    ${sel("trayMenu", "Tray menu", [["1", "Tray menu on"], ["0", "Tray menu off"]], state.trayMenu ? "1" : "0")}
    ${sel("osNote", "Notification", [["1", "Notification on"], ["0", "Notification off"]], state.osNote ? "1" : "0")}</div>`;
}

let toastTimer;
function render() {
  const scroll = document.getElementById("body")?.scrollTop || 0;
  document.documentElement.dataset.theme = resolveTheme(state.theme);
  const tray = state.screen !== "setup";
  document.getElementById("root").innerHTML = toString(html`<div class="menubar" aria-hidden="true"><span class="grow"></span><span class="tray-icon ${tray ? "on" : ""}">K${state.incoming.length ? html`<i></i>` : ""}</span><span>Wed 14:32</span></div>
  <div class="stage ${tray ? "tray" : ""}">${windowView()}<div class="stage-side">${osNote()}${osNote() ? html`<p class="hint">System notification when someone asks you for tokens. Answer right there.</p>` : ""}${yesNote()}${a_try()}${trayMenu()}${trayMenu() ? html`<p class="hint">Right-click on the tray icon: quick actions without opening the popover.</p>` : ""}</div></div>${mockBar()}`);
  const b = document.getElementById("body"); if (b) b.scrollTop = scroll;
}
const toast = (msg) => { state.toast = msg; render(); clearTimeout(toastTimer); toastTimer = setTimeout(() => { state.toast = null; render(); }, 2600); };

/* ---------- events ---------- */
const actions = {
  go: (s) => { state.screen = s; state.sheet = null; },
  toggle: (id) => { state.open[id] = !state.open[id]; },
  signin: () => { state.signin = "waiting"; setTimeout(() => { if (state.signin === "waiting") { state.signin = "idle"; state.step = 2; render(); } }, 1600); },
  step: (n) => { n = +n; if (n > 3) { state.screen = "accounts"; state.step = 0; return "Setup done. KeyConnect is in the menu bar."; } state.step = n; },
  rerun: () => { state.screen = "setup"; state.step = 0; },
  "signin-cancel": () => { state.signin = "idle"; },
  signout: () => { state.screen = "setup"; state.step = 0; },
  request: (id) => { state.sheet = { type: "request", account: id, pct: 20, duration: "1 week", note: "" }; },
  duration: (x) => { state.sheet.duration = x; },
  "send-request": () => { const s = state.sheet; const a = acc(s.account);
    state.outgoing.unshift({ id: `o${Date.now()}`, to: a.owner, account: a.id, pct: s.pct, status: "pending", ago: "Just now" });
    state.sheet = null; return `Sent. ${D.first(a.owner)} gets a notification.`; },
  connect: () => { state.sheet = { type: "connect", provider: "" }; },
  pick: (id) => { state.sheet.provider = id; },
  connected: () => { const p = D.providers.find((x) => x.id === state.sheet.provider); state.sheet = null; state.empty = false; return `${p.name} connected. Not shared until you choose.`; },
  close: () => { state.sheet = null; },
  "save-share": (id) => { const a = acc(id); const d = state.draft[id]; Object.assign(a.share, { open: d.open, limit: d.limit, spare: d.spare }); state.open[id] = false;
    return a.share.open ? `Saved. Others stop at ${a.share.limit}% of ${a.name}.` : `Saved. Only you use ${a.name}.`; },
  revoke: (arg) => { const [id, i] = arg.split(":"); const a = acc(id); const g = a.share.gives.splice(+i, 1)[0]; return `${D.first(g.to)} no longer gets tokens from ${a.name}`; },
  "sim-yes": () => { const o = state.outgoing.find((x) => x.status === "pending"); if (!o) return "No asks waiting. Ask someone first.";
    const a = acc(o.account); o.status = "granted"; o.granted = o.pct; o.ago = "Just now"; a.myShare = { pct: o.pct, used: 0, ends: "in 7 days" };
    state.chain.push(a.id); state.fresh = a.id; state.screen = "accounts"; state.sheet = null; state.yesNote = o.id; return null; },
  "sim-end": () => { const id = state.chain.find((x) => !mine(acc(x)) && acc(x).myShare?.ends) || state.chain.find((x) => !mine(acc(x))); if (!id) return "No gifts in your queue.";
    const a = acc(id); state.chain = state.chain.filter((x) => x !== id); const who = D.first(a.owner); delete a.myShare; if (state.fresh === id) state.fresh = null;
    return `${who}'s gift on ${a.name} ended. It left your queue.`; },
  "yes-off": () => { state.yesNote = null; },
  "chain-up": (i) => { i = +i; const c = state.chain; [c[i - 1], c[i]] = [c[i], c[i - 1]]; },
  "chain-down": (i) => { i = +i; const c = state.chain; [c[i + 1], c[i]] = [c[i], c[i + 1]]; },
  grant: (id) => { const r = state.incoming.find((x) => x.id === id); const a = acc(r.account); const pct = state.draft[id]?.pct ?? Math.min(r.pct, room(a)); if (state.osNote && r === state.incoming[0]) state.osNote = false;
    a.share.gives.push({ to: r.from, pct }); state.incoming = state.incoming.filter((x) => x !== r); return `${D.first(r.from)} now gets ${pct}% of ${a.name} ${every(a)}`; },
  decline: (id) => { const r = state.incoming.find((x) => x.id === id); state.incoming = state.incoming.filter((x) => x !== r); return `Told ${D.first(r.from)} no, nicely`; },
  theme: (t) => { state.theme = t; localStorage.setItem("kc-app-theme-pref", t); },
  pref: (k) => { state.prefs[k] = !state.prefs[k]; },
  review: () => { state.screen = "requests"; state.osNote = false; },
  "note-off": () => { state.osNote = false; },
  toast: (m) => m,
};

document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-action]"); if (!el) return;
  const fn = actions[el.dataset.action]; if (!fn) return;
  const msg = fn(el.dataset.arg); msg ? toast(msg) : render();
});
document.addEventListener("input", (e) => {
  const el = e.target; const b = el.dataset.bind; if (!b) return;
  const v = el.type === "range" ? +el.value : el.value;
  const out = (k, t) => document.querySelectorAll(`[data-out="${k}"]`).forEach((n) => { n.textContent = t; });
  if (b === "limit") { state.draft[el.dataset.arg].limit = v; out(`lim-${el.dataset.arg}`, `${v}%`); out(`say-${el.dataset.arg}`, `Others can use your tokens until ${v}% are used. The other ${100 - v}% are always yours.`); }
  if (b === "open" || b === "spare") { state.draft[el.dataset.arg][b] = el.checked; if (b === "open") render(); }
  if (b === "grant") { state.draft[el.dataset.arg].pct = v; out(`g-${el.dataset.arg}`, `${v}%`); out(`gb-${el.dataset.arg}`, `Yes, give ${v}%`); }
  if (b === "req") { state.sheet.pct = v; out("rq-pct", `${v}%`); }
  if (b === "note") state.sheet.note = v;
  if (b === "policy") { state.policy[el.dataset.arg] = v; out(el.id, `${v}%`); }
});
document.addEventListener("change", (e) => {
  const m = e.target.dataset.mock; if (!m) return;
  const v = e.target.value;
  if (m === "screen") { state.screen = v; state.sheet = null; state.step = 0; state.signin = "idle"; } else if (m === "role") { state.role = v; if (v === "user" && state.screen === "admin") state.screen = "settings"; }
  else if (m === "empty") state.empty = v === "1"; else if (m === "theme") actions.theme(v); else if (m === "osNote") state.osNote = v === "1"; else if (m === "trayMenu") state.trayMenu = v === "1";
  render();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && state.sheet) { state.sheet = null; render(); } });

[mqLight, mqMore].forEach((m) => m.addEventListener("change", () => { if (state.theme === "system") render(); }));
fetch("vendor/icons.svg").then((r) => r.text()).then((svg) => {
  const d = document.createElement("div"); d.style.display = "none"; d.innerHTML = svg; document.body.prepend(d); render();
});
