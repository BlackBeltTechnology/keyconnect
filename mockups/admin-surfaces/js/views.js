// View pieces both surfaces share: window meters, account cells, the queue walk and the ranked spare list.
import { html, cls } from "./lib/html.js";
import { duration } from "./lib/format.js";
import { icon, badge, status, planBadge, avatar } from "./components/ui.js";
import { PROVIDERS, person } from "./data.js";
import { KEY_INFO, showValue, binding } from "./rank.js";

export const accountCell = (a, withOwner = true) => html`<div class="row">${avatar(person(a.owner).name, true)}
  <div class="cell-main"><span>${a.name}</span><small>${PROVIDERS[a.provider].name} · ${a.tier}${withOwner ? html` · ${person(a.owner).name}` : ""}</small></div></div>`;

export const windowsCell = (a) => {
  if (a.plan === "rate_limited") return html`<span class="muted text-xs">No time window: ${a.slots - a.inflight} of ${a.slots} requests can run at once</span>`;
  if (a.plan === "metered") return html`<span class="muted text-xs">Pay per token: $${a.spent7d.toFixed(2)} of $${a.budget} spent this week</span>`;
  return html`<div class="wins">${a.windows.map((w) => {
    const tone = a.limit != null && w.used >= a.limit ? "danger" : "";
    return html`<div class="win" title="${w.name} window: ${w.used}% used, resets in ${duration(w.resetIn)}.${a.limit == null ? "" : ` The mark is where others must stop (${a.limit}%).`}"><span>${w.name}</span>
      <span class="track"><span class="fill ${tone}" data-w="${w.used}"></span>${a.limit == null ? "" : html`<span class="lim" data-left="${a.limit}"></span>`}</span>
      <span class="tnum nowrap">${w.used}%<span class="faint"> · resets ${duration(w.resetIn)}</span></span></div>`;
  })}</div>`;
};
/** Column header for meters: the mark, and what the red fill means. */
export const meterHead = (label) => html`${label} <span class="legend"><span class="lg-mark"></span>others stop here<span class="lg-red"></span>past it</span>`;

export const accountStatus = (a) => (a.status === "admin_disabled" ? badge("Paused", "warn", "player-pause") : status(a.status));

/** Ranked spare tokens as one compact table: the order's keys are the columns, the pick is marked, accounts the
 *  gate does not allow fold into a closed <details> underneath. */
export function spareList(result, { showClosed = true, pins = true } = {}) {
  const { spare, order } = result;
  if (!spare) return "";
  const picked = (i) => i === 0 && result.choice?.lane === "Group's spare tokens";
  return html`<div class="table-wrap" tabindex="0" role="region" aria-label="Spare tokens in ranked order"><table class="table ranked">
    <caption class="sr-only">Spare tokens in ranked order</caption>
    <thead><tr><th scope="col" class="r">#</th><th scope="col">Account</th>
      ${order.map((e, j) => html`<th scope="col" class="${j === 0 ? "k-first" : ""}" title="${KEY_INFO[e.key].hint}">${KEY_INFO[e.key].label}</th>`)}
      ${pins ? html`<th scope="col" class="r" title="Conversations that stay on this account. Fewer wins a tie.">Ongoing conversations</th>` : ""}</tr></thead>
    <tbody>${spare.allowed.map((s, i) => html`<tr class="${picked(i) ? "is-picked" : ""}">
      <td class="r num">${picked(i) ? icon("check", "icon-sm") : i + 1}</td>
      <td><div class="cell-main"><span>${s.account.name}</span><small>${person(s.account.owner).name}</small></div></td>
      ${order.map((e) => html`<td class="num">${showValue(s.account, e.key, order)}</td>`)}
      ${pins ? html`<td class="r num">${s.account.pins}</td>` : ""}</tr>`)}</tbody></table></div>
  ${showClosed && spare.closed.length ? closedList(spare.closed) : ""}`;
}

function closedList(closed) {
  return html`<details class="closed"><summary>${closed.length} more ${closed.length === 1 ? "account can't" : "accounts can't"} take this request (show why)</summary>
    <ul>${closed.map((c) => html`<li><span>${c.account.name} <span class="faint">· ${person(c.account.owner).name}</span></span><span class="muted">${c.why}</span></li>`)}</ul></details>`;
}

/** Why the pick ranks first, in plain words, from the order's first key. */
export function firstKeyReason(r) {
  let order = r.order;
  if (order[0]?.key === "owner") {
    if ((order[0].rank || []).includes(r.choice.account.owner)) return `${person(r.choice.account.owner).name.split(" ")[0]} is tried first in this group`;
    order = order.slice(1); // nobody tried first could answer: the sorting decided
  }
  const a = r.choice.account, k = order[0].key, v = showValue(a, k);
  if (k === "reset") return v.startsWith("never") ? "it has no reset window" : `its limit resets soonest (${v}), so its unused tokens would expire first`;
  if (k === "headroom") return `it has the most room left (${v})`;
  return `it comes first by ${KEY_INFO[k].label.toLowerCase()} (${v})`;
}

/** "Who answers?": the gate's three steps as a numbered list, each with a plain-language reason. */
export function answerSteps(r) {
  const who = person(r.who).name.split(" ")[0];
  const own = r.steps.filter((s) => s.lane === "own"), gift = r.steps.filter((s) => s.lane === "gift");
  const reasons = (steps) => steps.map((s) => `${s.account.name}: ${s.why.toLowerCase()}`).join("; ");
  const step = (state, title, text) => ({ state, title, text });
  const out = [];
  const ownHit = own.find((s) => s.ok), giftHit = gift.find((s) => s.ok);
  out.push(ownHit ? step("win", `${who}'s own accounts`, html`<b>${ownHit.account.name}</b> takes it. A person's own accounts always come first.`)
    : step("no", `${who}'s own accounts`, own.length ? `None can take it (${reasons(own)}).` : `${who} has no account of their own.`));
  if (!ownHit) out.push(giftHit ? step("win", `Gifts to ${who}`, html`<b>${giftHit.account.name}</b> from ${person(giftHit.account.owner).name} takes it (${giftHit.why.toLowerCase()}).`)
    : step("no", `Gifts to ${who}`, gift.length ? `None can take it (${reasons(gift)}).` : `Nobody gives ${who} tokens.`));
  if (r.spare) {
    const n = r.spare.allowed.length, m = n + r.spare.closed.length;
    out.push(r.choice ? step("win", `Shared accounts in ${r.group}`, html`${n} of ${m} can take it. <b>${r.choice.account.name}</b> goes first: ${firstKeyReason(r)}.`)
      : step("no", `Shared accounts in ${r.group}`, m ? `None of the ${m} can take it right now.` : `Nobody in ${r.group} shares an account.`));
  }
  return html`<ol class="decide" aria-label="How KeyConnect decided">${out.map((x, i) => html`<li data-state="${x.state}">
    <span class="decide-n" aria-hidden="true">${x.state === "win" ? icon("check", "icon-sm") : i + 1}</span>
    <div><div class="decide-t">${x.title}</div><div class="decide-d">${x.text}</div></div></li>`)}</ol>`;
}

export { binding, cls, planBadge };
