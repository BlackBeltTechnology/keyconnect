// View pieces of the plugin pages (ported from the approved mock: mockups/admin-surfaces/js/views.js, rank.js,
// order-editor.js): window meters, account status, the binding limit, sort-key names and the order sentence.
import { html } from "../lib/html.js";
import { duration } from "../lib/format.js";
import { badge, status } from "../components/ui.js";
import { person } from "./store.js";

export const KEY_INFO = {
  reset: { label: "Resets first" },
  headroom: { label: "Most room left" },
  planType: { label: "Plan type" },
  provider: { label: "Provider" },
  capacity: { label: "Biggest plan" },
  owner: { label: "Tried first" },
};
export const ALL_KEYS = Object.keys(KEY_INFO);

export const STRATEGIES = [
  { id: "expiring", label: "Expiring tokens first", keys: [{ key: "reset", dir: "asc" }, { key: "headroom", dir: "desc" }] },
  { id: "room", label: "Most room left first", keys: [{ key: "headroom", dir: "desc" }, { key: "reset", dir: "asc" }] },
];
// key order does not matter: keyconnect-api answers objects with sorted keys ({"dir", "key"})
const canon = (v) => (Array.isArray(v) ? v.map(canon) : v && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, canon(v[k])])) : v);
const same = (a, b) => JSON.stringify(canon(a)) === JSON.stringify(canon(b));

export function parts(order) {
  const pinned = order[0]?.key === "owner" ? order[0].rank || [] : [];
  const rest = order[0]?.key === "owner" ? order.slice(1) : order;
  const preset = STRATEGIES.find((s) => same(s.keys, rest));
  return { pinned, rest, mode: preset ? preset.id : "custom" };
}

/** One sentence for the current order ("Ana, Ben first, then expiring tokens first"). */
export function orderSentence(order) {
  const { pinned, rest, mode } = parts(order);
  const first = pinned.length ? pinned.map((id) => person(id).name.split(" ")[0]) : null;
  const how = mode === "custom" ? rest.map((e) => KEY_INFO[e.key]?.label.toLowerCase() || e.key).join(", then ") : STRATEGIES.find((s) => s.id === mode).label.toLowerCase();
  return first ? `${first.join(", ")} first, then ${how}` : how[0].toUpperCase() + how.slice(1);
}

function windowRooms(a) {
  const unusedGifts = a.gifts.reduce((s, g) => s + Math.max(0, g.pct - g.used), 0);
  return a.windows.map((w) => ({ ...w, room: (a.limit ?? 100) - w.used - unusedGifts }));
}
/** The limit that runs out first for the group. */
export function binding(a) {
  if (a.plan === "rate_limited" || a.plan === "unlimited") return { room: null, resetIn: null, name: "slots" };
  if (a.plan === "metered") return { room: null, resetIn: null, name: "rolling 7 days" };
  const ws = windowRooms(a);
  return ws.length ? ws.reduce((m, w) => (w.room < m.room ? w : m), ws[0]) : { room: null, resetIn: null, name: "none" };
}

export const windowsCell = (a) => {
  if (a.plan === "rate_limited" || a.plan === "unlimited") return html`<span class="muted text-xs">No time window</span>`;
  if (a.plan === "metered") return html`<span class="muted text-xs">Pay per token: $${a.spent7d.toFixed(2)}${a.budget ? ` of $${a.budget}` : ""} spent this week</span>`;
  if (!a.windows.length) return html`<span class="muted text-xs">Usage not read yet</span>`;
  return html`<div class="wins">${a.windows.map((w) => {
    const tone = a.limit != null && w.used >= a.limit ? "danger" : "";
    return html`<div class="win" title="${w.name} window: ${w.used}% used${w.resetIn != null ? `, resets in ${duration(w.resetIn)}` : ""}."><span>${w.name}</span>
      <span class="track"><span class="fill ${tone}" data-w="${w.used}"></span>${a.limit != null ? html`<span class="lim" data-left="${a.limit}"></span>` : ""}</span>
      <span class="tnum nowrap">${w.used}%${w.resetIn != null ? html`<span class="faint"> · resets ${duration(w.resetIn)}</span>` : ""}</span></div>`;
  })}</div>`;
};

export const accountStatus = (a) => (a.status === "admin_disabled" ? badge("Paused", "warn", "player-pause") : status(a.status));
