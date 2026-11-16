// KeyConnect desktop app mockup: one small window. Sign in, see accounts, request a share, grant a share.
import { html, toString, cls } from "./html.js";
import * as D from "./data.js";

const state = {
  screen: "accounts", signin: "idle", role: "admin", empty: false, osNote: true,
  theme: localStorage.getItem("kc-app-theme") || "dark",
  open: {}, sheet: null, toast: null, draft: {},
  accounts: structuredClone(D.accounts), incoming: structuredClone(D.incoming), outgoing: structuredClone(D.outgoing),
  tools: structuredClone(D.tools), policy: { ...D.policy }, groups: structuredClone(D.keycloakGroups),
  prefs: { launchAtLogin: true, notify: true },
};

/* ---------- helpers ---------- */
const icon = (n) => html`<svg class="icon" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const btn = ({ label, ic, kind = "", action, arg = "", title, disabled }) =>
  html`<button type="button" class="${cls("btn", kind, !label && "icon-only")}" data-action="${action}" data-arg="${arg}" ${title ? html`title="${title}" aria-label="${title}"` : ""} ${disabled ? "disabled" : ""}>${ic ? icon(ic) : ""}${label || ""}</button>`;
const acc = (id) => state.accounts.find((a) => a.id === id);
const mine = (a) => a.owner === D.me.id;
const binding = (a) => a.windows.reduce((m, w) => (w.used > m.used ? w : m), a.windows[0]);
const free = (a) => 100 - binding(a).used;
const shared = (a) => a.share.public + a.share.grants.reduce((s, g) => s + g.pct, 0);
const room = (a) => Math.max(0, 100 - state.policy.minReserve - shared(a));
const grantee = (to) => (to.startsWith("group:") ? `Group ${to.slice(6)}` : D.users[to].name);
const myLeft = (a) => Math.max(0, Math.min(a.myShare.pct - a.myShare.used, free(a)));
const sharingLine = (a) => {
  const parts = [a.share.public ? `${a.share.public}% public` : "", ...a.share.grants.map((g) => `${g.pct}% ${g.to.startsWith("group:") ? g.to.slice(6) : D.first(g.to)}`)].filter(Boolean);
  return parts.length ? `Shared: ${parts.join(", ")}` : "Not shared";
};

/** Split bar with its own key (approved colours: owner amber, grants teal, public stone). */
const split = (a, w) => {
  const s = w.split; const who = D.first(a.owner);
  const items = [["owner", who, s.owner], ["grant", "Grants", s.grant], ["public", "Public", s.public]].filter((i) => i[2] > 0);
  return html`<div class="bar" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${w.used}" aria-label="${a.name} ${w.label} window, ${w.used}% used">
      ${items.map(([k, , p]) => html`<i class="${k}" style="width:${p}%"></i>`)}</div>
    ${items.length ? html`<div class="key">${items.map(([k, l, p]) => html`<span><i class="${k}"></i>${l} <b>${p}%</b></span>`)}</div>` : ""}`;
};
const myBar = (a) => {
  const used = (a.myShare.used / a.myShare.pct) * 100;
  return html`<div class="bar" role="meter" aria-valuemin="0" aria-valuemax="${a.myShare.pct}" aria-valuenow="${a.myShare.used}" aria-label="Your use of ${a.name}">
    <i class="${used >= 90 ? "danger" : used >= 75 ? "warn" : "mine"}" style="width:${used}%"></i></div>`;
};

/* ---------- screens ---------- */
function signin() {
  const waiting = state.signin === "waiting";
  return html`<div class="signin">
    <div class="mark">K</div>
    <div style="display:grid;gap:var(--space-2)"><h1>KeyConnect</h1><p class="muted">Share AI subscriptions with your team. Your tools use them automatically.</p></div>
    ${waiting ? html`<div style="display:grid;gap:var(--space-3)"><div class="spinner" role="status" aria-label="Waiting"></div><p class="muted">Finish signing in in your browser.</p>${btn({ label: "Cancel", kind: "ghost", action: "signin-cancel" })}</div>`
      : html`<label class="field"><span class="label">Server</span><input class="input" value="${D.server.url}" aria-label="Server address"></label>
        ${btn({ label: "Sign in", ic: "login", kind: "primary block", action: "signin" })}
        <p class="hint">Opens your company sign-in (Keycloak) in the browser.</p>`}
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
    <button class="tab" role="tab" aria-selected="${state.screen === "requests"}" data-action="go" data-arg="requests">Requests${n ? html`<span class="count" aria-label="${n} waiting">${n}</span>` : ""}</button>
  </div>`;
}

function ownRow(a) {
  const open = state.open[a.id]; const w = binding(a);
  const d = state.draft[a.id] || (state.draft[a.id] = { public: a.share.public });
  const keeps = 100 - d.public - a.share.grants.reduce((s, g) => s + g.pct, 0);
  return html`<div class="card">
    <button class="row row-btn" data-action="toggle" data-arg="${a.id}" aria-expanded="${!!open}">
      <span class="logo" aria-hidden="true">${a.short}</span>
      <span class="grow"><span class="title" style="display:block">${a.name}</span>
        ${a.status === "needs_login" ? html`<span class="badge danger">${icon("alert-triangle")}Sign in again</span>` : html`<span class="sub">${sharingLine(a)}</span>`}</span>
      <span class="free"><b>${free(a)}%</b><span class="sub">free</span></span>
    </button>
    <div style="padding:0 var(--space-3) var(--space-3)">${split(a, w)}<p class="hint" style="margin-top:2px">${w.label} window resets in ${w.resetIn}</p></div>
    ${open ? html`<div class="expand">
      ${a.windows.length > 1 ? a.windows.filter((x) => x !== w).map((x) => html`<div><div class="kv"><span>${x.label} window</span><span class="num">${x.used}% used · resets in ${x.resetIn}</span></div>${split(a, x)}</div>`) : ""}
      <div class="field">
        <div class="kv"><label for="pub-${a.id}">Anyone in the team may use</label><span class="num" data-out="pub-${a.id}">${d.public}%</span></div>
        <input type="range" id="pub-${a.id}" min="0" max="${100 - state.policy.minReserve - a.share.grants.reduce((s, g) => s + g.pct, 0)}" step="5" value="${d.public}" data-bind="public" data-arg="${a.id}">
      </div>
      ${a.share.grants.length ? html`<div class="field"><span class="label">Granted on request</span>
        ${a.share.grants.map((g, i) => html`<div class="kv" style="align-items:center"><span style="color:var(--text)">${grantee(g.to)}</span><span class="row" style="padding:0;gap:var(--space-2)"><span class="num">${g.pct}%</span>${btn({ ic: "x", kind: "ghost sm", action: "revoke", arg: `${a.id}:${i}`, title: `Revoke ${grantee(g.to)}` })}</span></div>`)}</div>` : ""}
      <p class="hint" data-out="keeps-${a.id}">You keep at least ${keeps}% for yourself (team minimum ${state.policy.minReserve}%).</p>
      <div class="actions">${btn({ label: "Disconnect", kind: "ghost sm danger-text", action: "toast", arg: `${a.name} disconnected (mockup)` })}${btn({ label: "Save", kind: "primary sm", action: "save-share", arg: a.id })}</div>
    </div>` : ""}
  </div>`;
}

function sharedRow(a) {
  const left = myLeft(a); const w = binding(a);
  return html`<div class="card"><div class="row" style="padding-bottom:0">
      <span class="logo" aria-hidden="true">${a.short}</span>
      <span class="grow"><span class="title" style="display:block">${a.name}</span><span class="sub">${D.users[a.owner].name} · ${a.myShare.pct}% for you</span></span>
      <span class="free"><b>${left}%</b><span class="sub">left</span></span></div>
    <div style="padding:0 var(--space-3) var(--space-3)">${myBar(a)}
      <div class="kv" style="font-size:var(--text-xs);align-items:center"><span>You used ${a.myShare.used}% · resets in ${w.resetIn}</span>${btn({ label: "Ask for more", kind: "ghost sm", action: "request", arg: a.id })}</div></div>
  </div>`;
}

function otherRow(a) {
  const pend = state.outgoing.find((o) => o.account === a.id && o.status === "pending");
  const scope = a.status === "needs_login" ? "Owner needs to sign in again" : a.share.grants.length ? `Shared with ${a.share.grants.map((g) => grantee(g.to)).join(", ")}` : "Not shared";
  return html`<div class="card"><div class="row">
    <span class="logo" aria-hidden="true">${a.short}</span>
    <span class="grow"><span class="title" style="display:block">${a.name}</span><span class="sub">${D.users[a.owner].name} · ${scope}</span></span>
    ${pend ? html`<span class="badge accent">${icon("hourglass")}Asked ${pend.pct}%</span>`
      : btn({ label: "Request", kind: "sm", action: "request", arg: a.id, disabled: a.status === "needs_login" })}
  </div></div>`;
}

function accountsScreen() {
  if (state.empty) return html`<div class="empty">${icon("plug")}<p>No accounts yet. Connect a subscription you own, or ask a teammate for a share of theirs.</p>${btn({ label: "Connect account", ic: "plus", kind: "primary", action: "connect" })}</div>`;
  const own = state.accounts.filter(mine), sh = state.accounts.filter((a) => !mine(a) && a.myShare), rest = state.accounts.filter((a) => !mine(a) && !a.myShare);
  return html`
    <div class="section"><div class="section-head"><h2>Your accounts</h2>${btn({ label: "Connect", ic: "plus", kind: "ghost sm", action: "connect" })}</div>${own.map(ownRow)}</div>
    <div class="section"><div class="section-head"><h2>Shared with you</h2></div>${sh.map(sharedRow)}</div>
    <div class="section"><div class="section-head"><h2>Other accounts in your team</h2></div>${rest.map(otherRow)}</div>`;
}

function incomingCard(r) {
  const a = acc(r.account); const max = Math.min(room(a), state.policy.maxGrant);
  const d = state.draft[r.id] || (state.draft[r.id] = { pct: Math.min(r.pct, max) });
  return html`<div class="card" style="padding:var(--space-3);display:grid;gap:var(--space-3)">
    <div class="row" style="padding:0;align-items:flex-start"><span class="avatar" aria-hidden="true">${D.initials(r.from)}</span>
      <span class="grow"><span class="title" style="display:block;white-space:normal">${D.users[r.from].name} asks for ${r.pct}%</span><span class="sub">${a.name} · ${r.duration} · ${r.ago}</span></span></div>
    ${r.note ? html`<p class="note">${r.note}</p>` : ""}
    <div class="field"><div class="kv"><label for="g-${r.id}">Grant</label><span class="num" data-out="g-${r.id}">${d.pct}%</span></div>
      <input type="range" id="g-${r.id}" min="5" max="${max}" step="5" value="${d.pct}" data-bind="grant" data-arg="${r.id}">
      <p class="hint">You can grant up to ${max}% and still keep your ${state.policy.minReserve}% minimum.</p></div>
    <div class="actions">${btn({ label: "Decline", kind: "sm", action: "decline", arg: r.id })}<button type="button" class="btn primary sm" data-action="grant" data-arg="${r.id}" data-out="gb-${r.id}">Grant ${d.pct}%</button></div>
  </div>`;
}

function requestsScreen() {
  const st = { pending: ["accent", "hourglass", "Waiting"], granted: ["ok", "circle-check", "Granted"], declined: ["", "circle-x", "Declined"] };
  return html`
    <div class="section"><div class="section-head"><h2>Waiting for you</h2></div>
      ${state.incoming.length ? state.incoming.map(incomingCard) : html`<div class="card empty" style="padding:var(--space-4)">${icon("circle-check")}<p>No requests waiting.</p></div>`}</div>
    <div class="section"><div class="section-head"><h2>Your requests</h2></div>
      ${state.outgoing.length ? state.outgoing.map((o) => { const a = acc(o.account); const [tone, ic, label] = st[o.status];
        return html`<div class="card"><div class="row" style="align-items:flex-start"><span class="logo" aria-hidden="true">${a.short}</span>
          <span class="grow"><span class="title" style="display:block">${a.name}</span><span class="sub">Asked ${D.users[o.to].name} for ${o.pct}% · ${o.ago}</span>
            ${o.reason ? html`<p class="sub" style="margin-top:var(--space-1)">"${o.reason}"</p>` : ""}</span>
          <span class="badge ${tone}">${icon(ic)}${label}${o.granted ? ` ${o.granted}%` : ""}</span></div></div>`; })
        : html`<p class="hint">You haven't asked for anything yet.</p>`}</div>`;
}

function settingsScreen() {
  const theme = (t, l) => html`<button type="button" aria-pressed="${state.theme === t}" data-action="theme" data-arg="${t}">${l}</button>`;
  return html`
    <div class="card"><div class="row"><span class="avatar" aria-hidden="true">BM</span><span class="grow"><span class="title" style="display:block">${D.me.name}</span><span class="sub">${D.me.email}</span></span></div>
      <div style="padding:0 var(--space-3) var(--space-3)" class="chips">${D.me.groups.filter((g) => state.role === "admin" || g !== "admins").map((g) => html`<span class="badge">${g}</span>`)}<span class="hint" style="margin-left:var(--space-1)">Groups from Keycloak</span></div></div>
    <div class="section"><div class="section-head"><h2>Tools set up automatically</h2></div><div class="card">
      ${state.tools.map((t) => html`<div class="row"><span class="grow"><span class="title" style="display:block">${t.name}</span><span class="sub">${t.detail}</span></span>
        <input type="checkbox" class="switch" aria-label="Set up ${t.name}" ${t.on ? "checked" : ""} ${t.state === "missing" ? "disabled" : ""} data-action="tool" data-arg="${t.id}"></div>`)}</div></div>
    <div class="section"><div class="section-head"><h2>General</h2></div><div class="card">
      <label class="row"><span class="grow">Open at login</span><input type="checkbox" class="switch" ${state.prefs.launchAtLogin ? "checked" : ""} data-action="pref" data-arg="launchAtLogin"></label>
      <label class="row"><span class="grow">Notify me about requests</span><input type="checkbox" class="switch" ${state.prefs.notify ? "checked" : ""} data-action="pref" data-arg="notify"></label>
      <div class="row"><span class="grow" id="theme-l">Theme</span><div class="seg" role="group" aria-labelledby="theme-l" style="width:210px">${theme("dark", "Dark")}${theme("light", "Light")}${theme("contrast", "High contrast")}</div></div>
    </div></div>
    <div class="section"><div class="card">
      <div class="row"><span class="grow"><span class="title" style="display:block">Usage metrics</span><span class="sub">Your requests, tokens and costs</span></span>${btn({ label: "Open", ic: "external-link", kind: "sm", action: "toast", arg: "Opens metrics in the browser (mockup)" })}</div>
      ${state.role === "admin" ? html`<button class="row row-btn" data-action="go" data-arg="admin"><span class="grow"><span class="title" style="display:block">Admin</span><span class="sub">Sharing rules, visibility, gateway updates</span></span>${icon("chevron-right")}</button>` : ""}
    </div></div>
    <div class="section actions" style="justify-content:space-between"><span class="hint">${D.server.url}</span>${btn({ label: "Sign out", ic: "logout", kind: "sm", action: "signout" })}</div>`;
}

function adminScreen() {
  const p = state.policy;
  return html`
    <div class="card" style="margin-bottom:var(--space-4)"><div class="row"><span class="grow"><span class="title" style="display:block">Full admin console</span><span class="sub">Users, all accounts, catalog, routing, audit log</span></span><a class="btn sm" href="../web/#/admin" target="_blank" rel="noopener">${icon("external-link")}Open</a></div></div>
    <div class="section" style="margin-top:0"><div class="section-head"><h2>Sharing rules</h2></div><div class="card" style="padding:var(--space-3);display:grid;gap:var(--space-4)">
      <div class="field"><div class="kv"><label for="min-res">Owners always keep at least</label><span class="num" data-out="min-res">${p.minReserve}%</span></div>
        <input type="range" id="min-res" min="10" max="90" step="5" value="${p.minReserve}" data-bind="policy" data-arg="minReserve"></div>
      <div class="field"><div class="kv"><label for="max-g">Largest single grant</label><span class="num" data-out="max-g">${p.maxGrant}%</span></div>
        <input type="range" id="max-g" min="5" max="60" step="5" value="${p.maxGrant}" data-bind="policy" data-arg="maxGrant"></div>
      <label class="kv" style="align-items:center"><span>Unanswered requests expire after</span><select class="input" style="width:110px;height:var(--control-h-sm)"><option>3 days</option><option selected>7 days</option><option>14 days</option></select></label>
    </div></div>
    <div class="section"><div class="section-head"><h2>Visibility</h2></div><div class="card">
      <label class="row"><span class="grow"><span class="title" style="display:block">Everyone sees all accounts</span><span class="sub">Turn off to limit Keycloak groups to their own accounts</span></span>
        <input type="checkbox" class="switch" ${p.everyoneSeesEverything ? "checked" : ""} data-action="visibility"></label>
      ${p.everyoneSeesEverything ? "" : state.groups.map((g) => html`<div class="row" style="border-top:1px solid var(--border)"><span class="grow"><span class="title" style="display:block">${g.name}</span><span class="sub">${g.members} members</span></span>
        <div class="seg" role="group" aria-label="${g.name} can see" style="width:150px"><button type="button" aria-pressed="${g.scope === "all"}" data-action="scope" data-arg="${g.name}:all">Everything</button><button type="button" aria-pressed="${g.scope === "own"}" data-action="scope" data-arg="${g.name}:own">Own group</button></div></div>`)}
    </div></div>
    <div class="section"><div class="section-head"><h2>People</h2></div><div class="card"><div class="row"><span class="grow"><span class="title" style="display:block">${Object.keys(D.users).length} people, ${state.groups.length} groups</span><span class="sub">Accounts, groups and the admin role live in Keycloak</span></span>${btn({ label: "Keycloak", ic: "external-link", kind: "sm", action: "toast", arg: "Opens Keycloak admin (mockup)" })}</div></div></div>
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
    body = html`<div class="sheet-head"><h2 id="sheet-t">Ask for a share</h2>${btn({ ic: "x", kind: "ghost", action: "close", title: "Close" })}</div>
      <div class="row card"><span class="logo" aria-hidden="true">${a.short}</span><span class="grow"><span class="title" style="display:block">${a.name}</span><span class="sub">Owned by ${D.users[a.owner].name} · ${free(a)}% free right now</span></span></div>
      <div class="field"><div class="kv" style="align-items:baseline"><label for="rq-pct">How much of each window</label><span class="big-pct" data-out="rq-pct">${d.pct}%</span></div>
        <input type="range" id="rq-pct" min="5" max="${state.policy.maxGrant}" step="5" value="${d.pct}" data-bind="req"></div>
      <div class="field"><span class="label" id="dur-l">For how long</span><div class="seg" role="group" aria-labelledby="dur-l">${["1 day", "1 week", "Until revoked"].map((x) => html`<button type="button" aria-pressed="${d.duration === x}" data-action="duration" data-arg="${x}">${x}</button>`)}</div></div>
      <label class="field"><span class="label">Note for ${D.first(a.owner)} (optional)</span><textarea class="input" placeholder="What do you need it for?" data-bind="note"></textarea></label>
      <div class="actions">${btn({ label: "Cancel", kind: "ghost", action: "close" })}${btn({ label: "Send request", kind: "primary", action: "send-request" })}</div>`;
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
  if (state.screen === "signin") return html`<div class="window" role="application" aria-label="KeyConnect"><div class="titlebar"><span class="lights" aria-hidden="true"><i></i><i></i><i></i></span>KeyConnect</div>${signin()}</div>`;
  const main = { accounts: accountsScreen, requests: requestsScreen, settings: settingsScreen, admin: adminScreen }[state.screen]();
  const title = { settings: "Settings", admin: "Admin" }[state.screen];
  const back = { settings: "accounts", admin: "settings" }[state.screen];
  const on = state.tools.filter((t) => t.on).map((t) => t.name);
  return html`<div class="window" role="application" aria-label="KeyConnect">
    <div class="titlebar"><span class="lights" aria-hidden="true"><i></i><i></i><i></i></span>KeyConnect</div>
    ${head(title || "KeyConnect", back)}${title ? "" : tabs()}
    <main class="body" id="body">${main}</main>
    <div class="foot"><span class="dot" aria-hidden="true"></span><span>Connected</span><span class="faint">·</span><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${on.join(", ")} set up</span></div>
    ${sheet()}
    ${state.toast ? html`<div class="toast" role="status">${icon("circle-check")}${state.toast}</div>` : ""}
  </div>`;
}

function osNote() {
  const r = state.incoming[0];
  if (!state.osNote || !r || state.screen === "signin" || !state.prefs.notify) return "";
  return html`<div class="os-note" role="status"><span class="mark">K</span><div class="grow"><strong style="display:block">KeyConnect</strong>
    <span class="muted">${D.users[r.from].name} asks for ${r.pct}% of ${acc(r.account).name}</span>
    <div class="actions" style="justify-content:flex-start;margin-top:var(--space-2)">${btn({ label: "Review", kind: "sm", action: "review" })}${btn({ label: "Later", kind: "ghost sm", action: "note-off" })}</div></div></div>`;
}

function mockBar() {
  const sel = (id, label, opts, val) => html`<label><span class="sr-only">${label}</span><select data-mock="${id}" aria-label="${label}">${opts.map(([v, l]) => html`<option value="${v}" ${v === val ? "selected" : ""}>${l}</option>`)}</select></label>`;
  return html`<div class="mock-bar"><b>Mockup</b>
    ${sel("screen", "Screen", [["signin", "Sign in"], ["accounts", "Accounts"], ["requests", "Requests"], ["settings", "Settings"], ["admin", "Admin"]], state.screen)}
    ${sel("role", "Role", [["user", "Member"], ["admin", "Admin"]], state.role)}
    ${sel("empty", "Data", [["0", "With data"], ["1", "New user"]], state.empty ? "1" : "0")}
    ${sel("theme", "Theme", [["dark", "Dark"], ["light", "Light"], ["contrast", "High contrast"]], state.theme)}
    ${sel("osNote", "Notification", [["1", "Notification on"], ["0", "Notification off"]], state.osNote ? "1" : "0")}</div>`;
}

let toastTimer;
function render() {
  const scroll = document.getElementById("body")?.scrollTop || 0;
  document.documentElement.dataset.theme = state.theme;
  document.getElementById("root").innerHTML = toString(html`<div class="stage">${windowView()}<div class="stage-side">${osNote()}${osNote() ? html`<p class="hint">System notification, shown when someone asks for a share.</p>` : ""}</div></div>${mockBar()}`);
  const b = document.getElementById("body"); if (b) b.scrollTop = scroll;
}
const toast = (msg) => { state.toast = msg; render(); clearTimeout(toastTimer); toastTimer = setTimeout(() => { state.toast = null; render(); }, 2600); };

/* ---------- events ---------- */
const actions = {
  go: (s) => { state.screen = s; state.sheet = null; },
  toggle: (id) => { state.open[id] = !state.open[id]; },
  signin: () => { state.signin = "waiting"; setTimeout(() => { if (state.signin === "waiting") { state.signin = "idle"; state.screen = "accounts"; render(); } }, 1600); },
  "signin-cancel": () => { state.signin = "idle"; },
  signout: () => { state.screen = "signin"; },
  request: (id) => { state.sheet = { type: "request", account: id, pct: 20, duration: "1 week", note: "" }; },
  duration: (x) => { state.sheet.duration = x; },
  "send-request": () => { const s = state.sheet; const a = acc(s.account);
    state.outgoing.unshift({ id: `o${Date.now()}`, to: a.owner, account: a.id, pct: s.pct, status: "pending", ago: "Just now" });
    state.sheet = null; return `Request sent to ${D.users[a.owner].name}`; },
  connect: () => { state.sheet = { type: "connect", provider: "" }; },
  pick: (id) => { state.sheet.provider = id; },
  connected: () => { const p = D.providers.find((x) => x.id === state.sheet.provider); state.sheet = null; state.empty = false; return `${p.name} connected. Not shared until you choose.`; },
  close: () => { state.sheet = null; },
  "save-share": (id) => { const a = acc(id); a.share.public = state.draft[id].public; state.open[id] = false; return `${a.name}: ${a.share.public}% public saved`; },
  revoke: (arg) => { const [id, i] = arg.split(":"); const a = acc(id); const g = a.share.grants.splice(+i, 1)[0]; return `Revoked ${grantee(g.to)}`; },
  grant: (id) => { const r = state.incoming.find((x) => x.id === id); const a = acc(r.account); const pct = state.draft[id].pct;
    a.share.grants.push({ to: r.from, pct }); state.incoming = state.incoming.filter((x) => x !== r); return `Granted ${D.first(r.from)} ${pct}% of ${a.name}`; },
  decline: (id) => { const r = state.incoming.find((x) => x.id === id); state.incoming = state.incoming.filter((x) => x !== r); return `Declined ${D.first(r.from)}'s request`; },
  theme: (t) => { state.theme = t; localStorage.setItem("kc-app-theme", t); },
  tool: (id) => { const t = state.tools.find((x) => x.id === id); t.on = !t.on; return `${t.name} ${t.on ? "set up" : "no longer managed"}`; },
  pref: (k) => { state.prefs[k] = !state.prefs[k]; },
  visibility: () => { state.policy.everyoneSeesEverything = !state.policy.everyoneSeesEverything; },
  scope: (arg) => { const [n, s] = arg.split(":"); state.groups.find((g) => g.name === n).scope = s; },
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
  if (b === "public") { const a = acc(el.dataset.arg); state.draft[a.id].public = v; out(`pub-${a.id}`, `${v}%`);
    out(`keeps-${a.id}`, `You keep at least ${100 - v - a.share.grants.reduce((s, g) => s + g.pct, 0)}% for yourself (team minimum ${state.policy.minReserve}%).`); }
  if (b === "grant") { state.draft[el.dataset.arg].pct = v; out(`g-${el.dataset.arg}`, `${v}%`); out(`gb-${el.dataset.arg}`, `Grant ${v}%`); }
  if (b === "req") { state.sheet.pct = v; out("rq-pct", `${v}%`); }
  if (b === "note") state.sheet.note = v;
  if (b === "policy") { state.policy[el.dataset.arg] = v; out(el.id, `${v}%`); }
});
document.addEventListener("change", (e) => {
  const m = e.target.dataset.mock; if (!m) return;
  const v = e.target.value;
  if (m === "screen") { state.screen = v; state.sheet = null; } else if (m === "role") { state.role = v; if (v === "user" && state.screen === "admin") state.screen = "settings"; }
  else if (m === "empty") state.empty = v === "1"; else if (m === "theme") actions.theme(v); else if (m === "osNote") state.osNote = v === "1";
  render();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && state.sheet) { state.sheet = null; render(); } });

fetch("vendor/icons.svg").then((r) => r.text()).then((svg) => {
  const d = document.createElement("div"); d.style.display = "none"; d.innerHTML = svg; document.body.prepend(d); render();
});
