// The gate and the spare order, simplified for the mock but with the same shape as design D6/D9:
// one function decides what may serve, another ranks what may serve; the explainer and the
// group-admin preview both call explain(), so they can never disagree.
import { ACCOUNTS, PEOPLE, PROVIDERS, RULES, REALM_DEFAULT_ORDER, person } from "./data.js";
import { duration } from "./lib/format.js";

export const KEY_INFO = {
  reset: { label: "Resets first", hint: "The window that limits the account resets soonest. Tokens that would expire get used first.", kind: "dir", dirs: [["asc", "Earliest first"], ["desc", "Latest first"]] },
  headroom: { label: "Most room left", hint: "Spare room for the group after requests in flight.", kind: "dir", dirs: [["desc", "Most first"], ["asc", "Least first"]] },
  planType: { label: "Plan type", hint: "Rank plan types, for example unlimited plans before pay-per-token keys.", kind: "rank",
    values: [["unlimited", "Unlimited"], ["rate_limited", "Rate limited"], ["subscription_window", "Subscription windows"], ["subscription_requests", "Monthly requests"], ["prepaid", "Prepaid"], ["metered", "Pay per token"]] },
  provider: { label: "Provider", hint: "Rank providers. Unlisted providers go last.", kind: "rank",
    values: Object.entries(PROVIDERS).map(([k, v]) => [k, v.name]) },
  capacity: { label: "Biggest plan", hint: "Tokens per percent: bigger plans first.", kind: "dir", dirs: [["desc", "Biggest first"], ["asc", "Smallest first"]] },
  owner: { label: "Tried first", hint: "People whose accounts go first, in the admin's order. Everyone else is sorted after them.", kind: "rank", values: [] },
};
export const ALL_KEYS = Object.keys(KEY_INFO);

export const effectiveOrder = (group) => RULES[group].spareOrder || REALM_DEFAULT_ORDER;

/** Spare room per window for others: limit minus use minus unused gift reservations. */
function windowRooms(a) {
  const unusedGifts = a.gifts.reduce((s, g) => s + Math.max(0, g.pct - g.used), 0);
  return a.windows.map((w) => ({ ...w, room: a.limit - w.used - unusedGifts }));
}
export function binding(a) {
  if (a.plan === "rate_limited" || a.plan === "unlimited") return { room: Math.round(((a.slots - a.inflight) / a.slots) * 100), resetIn: null, name: "slots" };
  if (a.plan === "metered") { const cap = (a.budget * a.limit) / 100; return { room: Math.max(0, ((cap - a.spent7d) / a.budget) * 100), resetIn: null, name: "rolling 7 days" }; }
  const ws = windowRooms(a);
  return ws.reduce((m, w) => (w.room < m.room ? w : m), ws[0]);
}

/** Can the spare tokens serve `user` from `a` for `model`? Returns null when yes, else the reason. */
export function spareVerdict(a, user, model, group) {
  if (a.group !== group) return "Another group";
  if (!a.models.includes(model)) return "Doesn't serve this model";
  if (a.owner === user) return "Your own account (tried earlier in the queue)";
  if (a.status === "refresh_failing") return "Refresh failing: closed to others";
  if (a.status === "admin_disabled") return "Paused by an admin";
  if (!a.sharing) return "Owner doesn't share it";
  const b = binding(a);
  if (a.plan === "rate_limited") return a.inflight >= a.slots ? "All slots in use" : null;
  if (a.plan === "metered") return b.room < 0.5 ? `Others stop at $${((a.budget * a.limit) / 100).toFixed(0)} per week: $${a.spent7d.toFixed(2)} spent` : null;
  if (b.room < 0.5) return `${b.name} window at the ${a.limit}% limit for others`;
  return null;
}

export function sortValue(a, key) {
  const b = binding(a);
  switch (key) {
    case "reset": return b.resetIn == null ? Infinity : b.resetIn;
    case "headroom": return b.room;
    case "planType": return a.plan;
    case "provider": return a.provider;
    case "capacity": return a.capacity == null ? -Infinity : a.capacity;
    case "owner": return a.owner;
    default: return 0;
  }
}
export function showValue(a, key, order) {
  if (key === "owner" && order) { const r = order.find((e) => e.key === "owner")?.rank || []; const i = r.indexOf(a.owner); return i < 0 ? "no" : `yes, #${i + 1}`; }
  const v = sortValue(a, key);
  switch (key) {
    case "reset": return v === Infinity ? "never (no reset)" : `in ${duration(v)}`;
    case "headroom": return a.plan === "rate_limited" ? `${a.slots - a.inflight} of ${a.slots} slots` : `${Math.max(0, Math.round(v))}%`;
    case "planType": return KEY_INFO.planType.values.find(([k]) => k === v)?.[1] || v;
    case "provider": return PROVIDERS[v]?.name || v;
    case "capacity": return v === -Infinity ? "unknown" : `${Math.round(v / 1000)}k per %`;
    case "owner": return person(v)?.name || v;
    default: return "";
  }
}

function compare(order, x, y) {
  for (const e of order) {
    const vx = sortValue(x, e.key), vy = sortValue(y, e.key);
    let d = 0;
    if (KEY_INFO[e.key].kind === "rank") {
      const r = e.rank || [];
      const ix = r.includes(vx) ? r.indexOf(vx) : r.length, iy = r.includes(vy) ? r.indexOf(vy) : r.length;
      d = ix - iy;
    } else {
      d = vx === vy ? 0 : (vx < vy ? -1 : 1) * (e.dir === "desc" ? -1 : 1);
    }
    if (d) return d;
  }
  return x.pins - y.pins || x.id.localeCompare(y.id);
}

/** The whole decision for user's next new conversation on `model`. Side-effect free. */
export function explain(userId, model, order) {
  const u = person(userId);
  const group = u.home;
  const steps = [];
  // 1. own accounts
  const own = ACCOUNTS.filter((a) => a.owner === userId);
  for (const a of own) {
    const why = !a.models.includes(model) ? "Doesn't serve this model" : a.status !== "active" ? (a.status === "refresh_failing" ? "Refresh failing" : "Paused by an admin") : null;
    steps.push({ lane: "own", account: a, ok: !why, why: why || "Owner is never refused" });
    if (!why) return { who: userId, group, steps, choice: { account: a, lane: "Own account" }, order };
  }
  // 2. gifts
  for (const a of ACCOUNTS) for (const g of a.gifts) if (g.to === userId) {
    const left = g.pct - g.used;
    const why = !a.models.includes(model) ? "Doesn't serve this model" : left < 0.5 ? "Gift used up this week" : null;
    steps.push({ lane: "gift", account: a, gift: g, ok: !why, why: why || `Gift ${g.pct}% every ${g.every}: ${left}% left` });
    if (!why) return { who: userId, group, steps, choice: { account: a, lane: `Gift from ${person(a.owner).name}` }, order };
  }
  // 3. spare tokens
  const pool = ACCOUNTS.filter((a) => a.group === group && a.owner !== userId);
  const allowed = [], closed = [];
  for (const a of pool) {
    const why = spareVerdict(a, userId, model, group);
    (why ? closed : allowed).push({ account: a, why });
  }
  allowed.sort((x, y) => compare(order, x.account, y.account));
  const choice = allowed[0] ? { account: allowed[0].account, lane: "Group's spare tokens" } : null;
  const earliest = closed.map((c) => binding(c.account).resetIn).filter((v) => v != null).sort((p, q) => p - q)[0];
  return { who: userId, group, steps, spare: { allowed, closed }, choice, order, error: choice ? null : { code: "429 keyconnect_no_room", retry: earliest } };
}

export const membersOf = (group) => PEOPLE.filter((p) => p.home === group || p.askOnly.includes(group));
