// Spare-order editor of the group admin's "Spare order" page (design D15/D16; approved mock
// mockups/admin-surfaces/js/order-editor.js). Two parts: "Try first" (people pinned to the top, in the admin's order)
// and "Then sort the rest by" (a named strategy, or Custom: the sort-key builder). Stored as one spareOrder list:
// [{key: "owner", rank: [user ids]}?, ...strategy keys], so the gate and the schema are unchanged.
// The preview is the server's (POST /api/web/group/preview, routing.explain): this module only renders it.
import { count } from "../lib/format.js";
import { html } from "../lib/html.js";
import { icon, button, segmented } from "../components/ui.js";

export const KEY_INFO = {
  reset: { label: "Resets first", hint: "The window that limits the account resets soonest. Tokens that would expire get used first.", kind: "dir", dirs: [["asc", "Earliest first"], ["desc", "Latest first"]] },
  headroom: { label: "Most room left", hint: "Spare room for the group after requests in flight.", kind: "dir", dirs: [["desc", "Most first"], ["asc", "Least first"]] },
  planType: { label: "Plan type", hint: "Rank plan types, for example unlimited plans before pay-per-token keys.", kind: "rank",
    values: [["unlimited", "Unlimited"], ["rate_limited", "Rate limited"], ["subscription_window", "Subscription windows"], ["subscription_requests", "Monthly requests"], ["prepaid", "Prepaid"], ["metered", "Pay per token"]] },
  provider: { label: "Provider", hint: "Rank providers. Unlisted providers go last.", kind: "rank",
    values: [["anthropic", "Anthropic"], ["openai", "OpenAI"], ["google", "Google"], ["github-copilot", "GitHub Copilot"], ["moonshot", "Kimi"], ["deepseek", "DeepSeek"], ["zai", "GLM"], ["mistral", "Mistral"], ["openrouter", "OpenRouter"]] },
  capacity: { label: "Biggest plan", hint: "Tokens per percent: bigger plans first.", kind: "dir", dirs: [["desc", "Biggest first"], ["asc", "Smallest first"]] },
  owner: { label: "Tried first", hint: "People whose accounts go first, in the admin's order. Everyone else is sorted after them.", kind: "rank", values: [] },
};
export const ALL_KEYS = Object.keys(KEY_INFO);

export const STRATEGIES = [
  { id: "expiring", label: "Expiring tokens first", tag: "Recommended",
    text: "The account whose limit resets soonest goes first, so tokens that would expire unused get used.",
    keys: [{ key: "reset", dir: "asc" }, { key: "headroom", dir: "desc" }] },
  { id: "room", label: "Most room left first",
    text: "Spreads use across accounts, so no single account runs out early.",
    keys: [{ key: "headroom", dir: "desc" }, { key: "reset", dir: "asc" }],
    also: [[{ key: "headroom", dir: "desc" }]] }, // the rollback order of design D6 reads the same
];
// key order does not matter: keyconnect-api answers objects with sorted keys ({"dir", "key"})
const canon = (v) => (Array.isArray(v) ? v.map(canon) : v && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, canon(v[k])])) : v);
export const same = (a, b) => JSON.stringify(canon(a)) === JSON.stringify(canon(b));

/** Split a stored spareOrder into its parts. */
export function parts(order, ui = {}) {
  const pinned = order[0]?.key === "owner" ? order[0].rank || [] : [];
  const rest = order[0]?.key === "owner" ? order.slice(1) : order;
  const preset = STRATEGIES.find((s) => same(s.keys, rest) || (s.also || []).some((k) => same(k, rest)));
  return { pinned, rest, mode: ui.custom || !preset ? "custom" : preset.id };
}
const join = (pinned, rest) => (pinned.length ? [{ key: "owner", rank: pinned }, ...rest] : rest);

/**
 * get(): current spareOrder list; set(list): store it and re-render; ui: {custom} kept by the page;
 * allowed: sort keys this group may use ("owner" enables Try first); people: [{user_id, name, shares}] (home members).
 */
export function orderEditor({ get, ui, allowed, people, prefix = "oe" }) {
  const { pinned, rest, mode } = parts(get(), ui);
  const canPin = allowed.includes("owner");
  const who = (id) => people.find((p) => p.user_id === id) || { user_id: id, name: "Someone who left the group", shares: [] };
  const pinMeta = (p) => (p.shares.length ? `Shares ${p.shares.join(", ")}` : "Shares no account, so this changes nothing");
  const pinRow = (id, i) => { const p = who(id); return html`<li class="${p.shares.length ? "" : "oe-pin-none"}"><span class="oe-n" aria-hidden="true">${i + 1}</span>
    <span class="grow"><span class="oe-pin-name">${p.name}</span><span class="oe-pin-meta">${pinMeta(p)}</span></span>
    <span class="row gap-1">
      <button type="button" class="btn btn-ghost btn-sm btn-icon" data-action="${prefix}Up" data-i="${i}" aria-label="Move ${p.name} up" title="Move up" ${i === 0 ? "disabled" : ""}>${icon("chevron-down", "icon-sm rot-180")}</button>
      ${button({ icon: "chevron-down", variant: "ghost", size: "sm", title: `Move ${p.name} down`, action: `${prefix}Down`, attrs: `data-i="${i}"`, disabled: i === pinned.length - 1 })}
      ${button({ icon: "x", variant: "ghost", size: "sm", title: `Remove ${p.name}`, action: `${prefix}Unpin`, attrs: `data-i="${i}"` })}</span></li>`; };
  const free = people.filter((p) => !pinned.includes(p.user_id));
  const strat = (s) => html`<label class="oe-card" for="${prefix}-s-${s.id}"><input type="radio" name="${prefix}-strategy" id="${prefix}-s-${s.id}" data-change="${prefix}Mode" value="${s.id}" ${mode === s.id ? "checked" : ""}>
    <span><span class="oe-card-t">${s.label}${s.tag ? html` <span class="badge">${s.tag}</span>` : ""}</span><span class="oe-card-d">${s.text}</span></span></label>`;
  return html`<div class="oe">
    <section class="oe-part" aria-labelledby="${prefix}-h1">
      <h3 class="oe-h" id="${prefix}-h1">Try first</h3>
      <p class="muted text-sm">Accounts of these people go first, in this order, while they have room.</p>
      ${!canPin ? html`<p class="oe-locked">${icon("lock", "icon-sm")}Not allowed in this group. A realm admin can allow it.</p>`
        : html`${pinned.length ? html`<ol class="oe-pins">${pinned.map(pinRow)}</ol>` : ""}
        <div class="row mt-2"><select class="select" aria-label="Person to try first" data-change="${prefix}Pin"><option value="">Add a person…</option>${free.map((p) => html`<option value="${p.user_id}">${p.name}</option>`)}</select></div>`}
    </section>
    <section class="oe-part" aria-labelledby="${prefix}-h2">
      <h3 class="oe-h" id="${prefix}-h2">${pinned.length ? "Then sort everyone else's accounts by" : "Sort the accounts by"}</h3>
      <fieldset class="oe-cards"><legend class="sr-only">Sorting</legend>${STRATEGIES.map(strat)}
        <label class="oe-card" for="${prefix}-s-custom"><input type="radio" name="${prefix}-strategy" id="${prefix}-s-custom" data-change="${prefix}Mode" value="custom" ${mode === "custom" ? "checked" : ""}>
          <span><span class="oe-card-t">Custom</span><span class="oe-card-d">Your own rules, in the order you choose.</span></span></label></fieldset>
      ${mode === "custom" ? customBuilder(rest, allowed, prefix) : ""}
      <p class="faint text-xs">Ties: ${{ expiring: "most room left, then ", room: "resets soonest, then " }[mode] || ""}fewest ongoing conversations, then the account name.</p>
    </section>
  </div>`;
}

function customBuilder(rest, allowed, prefix) {
  const unused = ALL_KEYS.filter((k) => k !== "owner" && !rest.some((e) => e.key === k));
  const entry = (e, i) => {
    const k = KEY_INFO[e.key];
    const opts = k.kind === "dir"
      ? segmented(k.dirs.map(([d, l]) => ({ id: d, label: l })), e.dir, `${prefix}Dir-${i}`, `${k.label} direction`)
      : html`<div class="rank">${(e.rank || []).map((v, j) => html`<span class="chip">${j + 1}. ${k.values.find(([x]) => x === v)?.[1] || v}${button({ icon: "x", variant: "ghost", size: "sm", title: "Remove from ranking", action: `${prefix}RankRm`, attrs: `data-i="${i}" data-v="${v}"` })}</span>`)}
          <select class="select" aria-label="Add to ${k.label} ranking" data-change="${prefix}RankAdd" data-i="${i}"><option value="">Add…</option>${k.values.filter(([v]) => !(e.rank || []).includes(v)).map(([v, l]) => html`<option value="${v}">${l}</option>`)}</select>
          <span class="faint text-xs">Anything not listed goes last.</span></div>`;
    return html`<li><div><strong>${k.label}</strong><div class="muted text-xs">${k.hint}</div><div class="opts">${opts}</div></div>
      <div class="row gap-1">
        <button type="button" class="btn btn-ghost btn-sm btn-icon" data-action="${prefix}KeyUp" data-i="${i}" aria-label="Move ${k.label} up" title="Move up" ${i === 0 ? "disabled" : ""}>${icon("chevron-down", "icon-sm rot-180")}</button>
        ${button({ icon: "chevron-down", variant: "ghost", size: "sm", title: "Move down", action: `${prefix}KeyDown`, attrs: `data-i="${i}"`, disabled: i === rest.length - 1 })}
        ${button({ icon: "x", variant: "ghost", size: "sm", title: `Remove ${k.label}`, action: `${prefix}KeyRm`, attrs: `data-i="${i}"`, disabled: rest.length === 1 })}</div></li>`;
  };
  return html`<div class="oe-custom"><ol class="order">${rest.map(entry)}</ol>
    <div class="row mt-2"><select class="select" id="${prefix}-add-key" aria-label="Sort key to add">${unused.map((k) => html`<option value="${k}" ${allowed.includes(k) ? "" : "disabled"}>${KEY_INFO[k].label}${allowed.includes(k) ? "" : " (not allowed)"}</option>`)}</select>
      ${button({ label: "Add", icon: "plus", size: "sm", action: `${prefix}KeyAdd`, disabled: !unused.some((k) => allowed.includes(k)) })}</div></div>`;
}

/** Action handlers for orderEditor; spread them into the page's actions. */
export function orderActions({ get, set, ui, prefix = "oe" }) {
  const U = typeof ui === "function" ? ui : () => ui;
  const P = () => parts(get(), U());
  const at = (el) => Number(el.dataset.i);
  const move = (arr, i, j) => { const a = [...arr]; [a[i], a[j]] = [a[j], a[i]]; return a; };
  const setRest = (rest) => set(join(P().pinned, rest));
  const a = {
    [`${prefix}Pin`]: (el) => { if (el.value) set(join([...P().pinned, el.value], P().rest)); },
    [`${prefix}Unpin`]: (el) => set(join(P().pinned.filter((_, i) => i !== at(el)), P().rest)),
    [`${prefix}Up`]: (el) => set(join(move(P().pinned, at(el), at(el) - 1), P().rest)),
    [`${prefix}Down`]: (el) => set(join(move(P().pinned, at(el), at(el) + 1), P().rest)),
    [`${prefix}Mode`]: (el) => {
      U().custom = el.value === "custom";
      if (!U().custom) setRest(structuredClone(STRATEGIES.find((s) => s.id === el.value).keys)); else set(get());
    },
    [`${prefix}KeyUp`]: (el) => setRest(move(P().rest, at(el), at(el) - 1)),
    [`${prefix}KeyDown`]: (el) => setRest(move(P().rest, at(el), at(el) + 1)),
    [`${prefix}KeyRm`]: (el) => setRest(P().rest.filter((_, i) => i !== at(el))),
    [`${prefix}KeyAdd`]: () => { const k = document.getElementById(`${prefix}-add-key`).value; const info = KEY_INFO[k];
      setRest([...P().rest, info.kind === "dir" ? { key: k, dir: info.dirs[0][0] } : { key: k, rank: [] }]); },
    [`${prefix}RankAdd`]: (el) => { if (!el.value) return; const r = structuredClone(P().rest); r[at(el)].rank = [...(r[at(el)].rank || []), el.value]; setRest(r); },
    [`${prefix}RankRm`]: (el) => { const r = structuredClone(P().rest); r[at(el)].rank = r[at(el)].rank.filter((v) => v !== el.dataset.v); setRest(r); },
  };
  for (let i = 0; i < 6; i++) a[`${prefix}Dir-${i}`] = (el) => { const r = structuredClone(P().rest); r[i].dir = el.dataset.value; setRest(r); };
  return a;
}

/** One sentence for an order, in strategy names ("Ben, Mei first, then expiring tokens first"). */
export function orderSentence(order, people = []) {
  const { pinned, rest, mode } = parts(order);
  const first = pinned.map((id) => (people.find((p) => p.user_id === id)?.name || "someone").split(" ")[0]);
  const how = mode === "custom" ? rest.map((e) => KEY_INFO[e.key].label.toLowerCase()).join(", then ") : STRATEGIES.find((s) => s.id === mode).label.toLowerCase();
  return first.length ? `${first.join(", ")} first, then ${how}` : how[0].toUpperCase() + how.slice(1);
}

const left = (ms) => { const m = Math.max(1, Math.round((ms - Date.now()) / 60_000)); return m < 60 ? `${m} min` : m < 2880 ? `${Math.round(m / 60)} h` : count(Math.round(m / 1440), "day"); };
/** Why an account has its place: what the chosen order compares ("resets in 2 h · 40% left"). */
const facts = (v) => [v?.reset != null ? `resets in ${left(v.reset)}` : "", v?.headroom != null ? `${Math.round(v.headroom)}% left` : ""].filter(Boolean).join(" · ");
/** The accounts that would answer one person's next request to one model, in the order they are tried. */
export function orderPreview({ result, options, pv, group, prefix = "oe" }) {
  const person = options.people.find((p) => p.user_id === pv.user);
  const first = (person?.name || "They").split(" ")[0];
  const select = html`<div class="oe-pv"><label><span>Person</span><select class="select" aria-label="Person" data-change="${prefix}PvUser">${options.people.map((p) => html`<option value="${p.user_id}" ${p.user_id === pv.user ? "selected" : ""}>${p.name}</option>`)}</select></label>
    <label><span>Model</span><select class="select" aria-label="Model" data-change="${prefix}PvModel">${options.models.map((m) => html`<option value="${m}" ${m === pv.model ? "selected" : ""}>${m}</option>`)}</select></label></div>`;
  if (!options.models.length) return html`<div class="oe-preview">${html`<p class="muted text-sm">Nobody in ${group} shares an account yet, so there is nothing to preview.</p>`}</div>`;
  if (!result) return html`<div class="oe-preview">${select}<div class="skeleton sk-line w-40 mt-2"></div></div>`;
  if (result.error) return html`<div class="oe-preview">${select}<p class="muted text-sm mt-2">${result.error}</p></div>`;
  const ok = result.ranked.filter((r) => r.ok), no = result.ranked.filter((r) => !r.ok);
  const row = (a, n) => html`<li class="${a.ok ? "" : "oe-out"}"><span class="oe-n" aria-hidden="true">${n || icon("circle-x", "icon-sm")}</span>
    <span class="grow"><span class="oe-pin-name">${a.label}</span><span class="oe-pin-meta">${[a.owner || "Group account", a.ok ? facts(a.values) : a.reason].filter(Boolean).join(" · ")}</span></span>
    ${n === 1 ? html`<span class="badge badge-accent">Answers</span>` : ""}</li>`;
  return html`<div class="oe-preview">${select}<div role="status">
    ${ok.length ? html`<ol class="oe-pins oe-tried">${ok.map((a, k) => row(a, k + 1))}${no.map((a) => row(a))}</ol>
      <p class="muted text-sm mt-2">${ok.length > 1 ? "If the first one is full, the next one answers." : "If it is full, nobody else can answer."}</p>`
    : html`<div class="answer answer-no"><div><div class="answer-t"><b>No account can answer.</b> ${first} would be told there is no room.</div></div></div>${no.length ? html`<ol class="oe-pins oe-tried">${no.map((a) => row(a))}</ol>` : ""}`}</div>
    ${result.tried_first.filter((t) => t.note).map((t) => html`<p class="oe-skip text-sm mt-2">${icon("info-circle", "icon-sm")}<span>${t.name.split(" ")[0]} is tried first but shares no account.</span></p>`)}
  </div>`;
}
