// Spare-order editor, shared by the group admin's "Spare order" page and the realm admin's Groups and rules page.
// Two parts: "Try first" (people the admin pins to the top, in the admin's order; their accounts skip the sorting)
// and "Then sort the rest by" (a named strategy, or Custom: the sort-key builder). Stored as one spareOrder list:
// [{key: "owner", rank: [pinned ids]}?, ...strategy keys], so the gate and the schema are unchanged (design D15).
import { html } from "./lib/html.js";
import { icon, button, segmented } from "./components/ui.js";
import { KEY_INFO, ALL_KEYS } from "./rank.js";
import { person, ACCOUNTS, PEOPLE, MODELS } from "./data.js";
import { explain } from "./rank.js";
import { firstKeyReason } from "./views.js";

export const STRATEGIES = [
  { id: "expiring", label: "Expiring tokens first", tag: "Recommended",
    text: "The account whose limit resets soonest goes first, so tokens that would expire unused get used. Ties: most room left.",
    keys: [{ key: "reset", dir: "asc" }, { key: "headroom", dir: "desc" }] },
  { id: "room", label: "Most room left first",
    text: "Spreads use across accounts, so no single account runs out early. Ties: resets soonest.",
    keys: [{ key: "headroom", dir: "desc" }, { key: "reset", dir: "asc" }] },
];
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** Split a stored spareOrder into its parts. */
export function parts(order, ui = {}) {
  const pinned = order[0]?.key === "owner" ? order[0].rank || [] : [];
  const rest = order[0]?.key === "owner" ? order.slice(1) : order;
  const preset = STRATEGIES.find((s) => same(s.keys, rest));
  return { pinned, rest, mode: ui.custom || !preset ? "custom" : preset.id };
}
const join = (pinned, rest) => (pinned.length ? [{ key: "owner", rank: pinned }, ...rest] : rest);

/** One sentence for the current order ("Ana's and Ben's accounts first, then expiring tokens first"). */
export function orderSentence(order) {
  const { pinned, rest, mode } = parts(order);
  const first = pinned.length ? pinned.map((id) => person(id).name.split(" ")[0]) : null;
  const how = mode === "custom" ? rest.map((e) => KEY_INFO[e.key].label.toLowerCase()).join(", then ") : STRATEGIES.find((s) => s.id === mode).label.toLowerCase();
  return first ? `${first.join(", ")} first, then ${how}` : how[0].toUpperCase() + how.slice(1);
}

/**
 * get(): current spareOrder list; set(list): store it and re-render; ui: {custom} kept by the page (or a getter);
 * allowed: sort keys this group may use ("owner" enables Try first); people: [id, name] candidates (home members).
 */
export function orderEditor({ get, set, ui, allowed, people, prefix = "oe" }) {
  const { pinned, rest, mode } = parts(get(), ui);
  const canPin = allowed.includes("owner");
  const shared = (id) => ACCOUNTS.filter((a) => a.owner === id && a.sharing && a.group === person(id).home);
  const pinMeta = (id) => { const s = shared(id); return s.length ? `Shares ${s.map((a) => a.name).join(", ")}` : "Shares no account, so this changes nothing"; };
  const pinRow = (id, i) => html`<li class="${shared(id).length ? "" : "oe-pin-none"}"><span class="oe-n" aria-hidden="true">${i + 1}</span>
    <span class="grow"><span class="oe-pin-name">${person(id).name}</span><span class="oe-pin-meta">${pinMeta(id)}</span></span>
    <span class="row gap-1">
      <button type="button" class="btn btn-ghost btn-sm btn-icon" data-action="${prefix}Up" data-i="${i}" aria-label="Move ${person(id).name} up" title="Move up" ${i === 0 ? "disabled" : ""}>${icon("chevron-down", "icon-sm rot-180")}</button>
      ${button({ icon: "chevron-down", variant: "ghost", size: "sm", title: `Move ${person(id).name} down`, action: `${prefix}Down`, attrs: `data-i="${i}"`, disabled: i === pinned.length - 1 })}
      ${button({ icon: "x", variant: "ghost", size: "sm", title: `Remove ${person(id).name}`, action: `${prefix}Unpin`, attrs: `data-i="${i}"` })}</span></li>`;
  const free = people.filter(([id]) => !pinned.includes(id));
  const strat = (s) => html`<label class="oe-card" for="${prefix}-s-${s.id}"><input type="radio" name="${prefix}-strategy" id="${prefix}-s-${s.id}" data-change="${prefix}Mode" value="${s.id}" ${mode === s.id ? "checked" : ""}>
    <span><span class="oe-card-t">${s.label}${s.tag ? html` <span class="badge">${s.tag}</span>` : ""}</span><span class="oe-card-d">${s.text}</span></span></label>`;
  return html`<div class="oe">
    <section class="oe-part" aria-labelledby="${prefix}-h1">
      <h3 class="oe-h" id="${prefix}-h1"><span class="oe-step">1</span>Try first</h3>
      <p class="muted text-sm">Their accounts go first, in this order, whenever they have room. Sorting doesn't move them. Use it for someone who wants their tokens used, for example before a holiday.</p>
      ${!canPin ? html`<p class="oe-locked">${icon("lock", "icon-sm")}Not allowed in this group. A realm admin can allow it.</p>`
        : html`${pinned.length ? html`<ol class="oe-pins">${pinned.map(pinRow)}</ol>` : html`<p class="oe-empty">Nobody. Everyone's accounts are sorted below.</p>`}
        <div class="row mt-2"><select class="select" aria-label="Person to try first" data-change="${prefix}Pin"><option value="">Add a person…</option>${free.map(([id, name]) => html`<option value="${id}">${name}</option>`)}</select></div>`}
    </section>
    <section class="oe-part" aria-labelledby="${prefix}-h2">
      <h3 class="oe-h" id="${prefix}-h2"><span class="oe-step">2</span>${pinned.length ? "Then sort everyone else's accounts by" : "Sort the accounts by"}</h3>
      <fieldset class="oe-cards"><legend class="sr-only">Sorting</legend>${STRATEGIES.map(strat)}
        <label class="oe-card" for="${prefix}-s-custom"><input type="radio" name="${prefix}-strategy" id="${prefix}-s-custom" data-change="${prefix}Mode" value="custom" ${mode === "custom" ? "checked" : ""}>
          <span><span class="oe-card-t">Custom</span><span class="oe-card-d">Build your own: plan type, provider, biggest plan and more, in the order you choose.</span></span></label></fieldset>
      ${mode === "custom" ? customBuilder(rest, allowed, prefix) : ""}
      <p class="faint text-xs mt-2">Ties after that: fewest ongoing conversations, then the account name.</p>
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
  a[`${prefix}PvUser`] = (el) => { U().pv = { ...(U().pv || {}), user: el.value }; set(get()); };
  a[`${prefix}PvModel`] = (el) => { U().pv = { ...(U().pv || {}), model: el.value }; set(get()); };
  for (let i = 0; i < 6; i++) a[`${prefix}Dir-${i}`] = (el) => { const r = structuredClone(P().rest); r[i].dir = el.dataset.value; setRest(r); };
  return a;
}

/** Live preview in the "Who answers?" wording: one person, one model, the answer and the order it used. */
export function orderPreview({ order, group, prev, prefix = "oe" }) {
  const users = PEOPLE.filter((p) => p.home === group);
  const r = explain(prev.user, prev.model, order);
  const first = person(prev.user).name.split(" ")[0];
  const pick = r.choice?.account;
  const answer = pick ? html`<div class="answer" role="status"><div><div class="answer-t"><b>${pick.name}</b>, owned by ${person(pick.owner).name}, answers.</div>
      <div class="answer-d">${r.choice.lane === "Own account" ? `It is ${first}'s own account, so the order doesn't matter here.` : r.choice.lane.startsWith("Gift") ? `${person(pick.owner).name} gives ${first} part of it, so the order doesn't matter here.` : html`Shared in ${group}: ${firstKeyReason(r)}.`}</div></div></div>`
    : html`<div class="answer answer-no" role="status"><div><div class="answer-t"><b>No account can answer.</b> ${first} would be told there is no room.</div></div></div>`;
  const tried = r.spare ? r.spare.allowed.map((s) => s.account) : [];
  const pinned = parts(order).pinned;
  const skipped = (r.spare?.closed || []).filter((c) => pinned.includes(c.account.owner) && c.account.owner !== prev.user && c.why !== "Doesn't serve this model");
  const noShare = pinned.filter((id) => id !== prev.user && !ACCOUNTS.some((a) => a.owner === id && a.group === group && a.models.includes(prev.model)));
  return html`<div class="oe-preview">
    <div class="ask ask-sm"><span>If</span><select class="select" aria-label="Person" data-change="${prefix}PvUser">${users.map((p) => html`<option value="${p.id}" ${p.id === prev.user ? "selected" : ""}>${p.name}</option>`)}</select>
      <span>asks for</span><select class="select" aria-label="Model" data-change="${prefix}PvModel">${MODELS.map((m) => html`<option value="${m.id}" ${m.id === prev.model ? "selected" : ""}>${m.label}</option>`)}</select></div>
    ${answer}
    ${skipped.length || noShare.length ? html`<p class="oe-skip text-sm mt-2">${icon("info-circle", "icon-sm")}<span>Tried first but skipped: ${[...skipped.map((c) => `${person(c.account.owner).name.split(" ")[0]}'s ${c.account.name} (${c.why.toLowerCase()})`), ...noShare.map((id) => `${person(id).name.split(" ")[0]} (shares nothing for this model)`)].join("; ")}.</span></p>` : ""}
    ${tried.length > 1 ? html`<p class="muted text-sm mt-2">Then, if it is full: ${tried.slice(1).map((a) => `${a.name} (${person(a.owner).name.split(" ")[0]})`).join(", then ")}.</p>` : ""}
  </div>`;
}
