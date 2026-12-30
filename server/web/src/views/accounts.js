// Accounts split bar (Metrics → Accounts), ported from mockups/web/js/views/accounts.js. Sharing actions are desktop-only.
import * as f from "../lib/format.js";
import { quotaBar, quotaKey } from "../components/ui.js";

/** Splits one window into owner, Gifts, Group and Outside KeyConnect. The provider total (`used_pct`) wins: when
 * KeyConnect attributed more than the provider reports, the attributed parts are scaled down to the total and
 * Outside is 0; otherwise Outside is the rest. No segment is negative; the segments sum to the total. */
export function splitWindow(w) {
  const parts = [w.owner_pct, w.gifts_pct, w.group_pct].map((v) => Math.max(0, v || 0));
  const attributed = parts.reduce((a, b) => a + b, 0);
  const total = w.used_pct == null ? attributed : Math.max(0, w.used_pct);
  const k = attributed > total && attributed > 0 ? total / attributed : 1;
  const [owner, gifts, group] = parts.map((v) => v * k);
  return { total, owner, gifts, group, outside: Math.max(0, total - attributed * k) };
}

const WINDOW_LABEL = { "5h": "5-hour window", "1d": "Daily window", "7d": "Weekly", "1mo": "Monthly window" };

/** One split bar, labelled in place: owner (named), Gifts, Group, Outside KeyConnect. */
export function splitBar(a, w, { compact, meId } = {}) {
  const s = splitWindow(w);
  const who = !a.owner ? (a.shared_all ? "All groups" : "The group") : a.owner.user_id === meId ? "You" : a.owner.name.split(" ")[0];
  const items = [{ kind: "owner", label: compact || !a.owner ? who : `${who} (owner)`, pct: s.owner }, { kind: "grant", label: "Gifts", pct: s.gifts },
    { kind: "public", label: "Group", pct: s.group }, { kind: "outside", label: "Outside KeyConnect", pct: s.outside }];
  const label = WINDOW_LABEL[w.window] || w.window;
  // stale or missing snapshot (usage-kpis "Usage unknown"): no percentage anywhere, owner-only use
  if (w.used_pct == null) return quotaBar({ label, right: "Usage unknown, shared use paused", aria: `${a.label} ${label}`, segments: [] });
  return quotaBar({ label, right: `${f.pct(s.total)} used`, aria: `${a.label} ${label}`,
    segments: items.map((i) => ({ pct: i.pct, kind: i.kind, label: `${i.label}: ${Math.round(i.pct)}%` })),
    meta: quotaKey(items, compact ? null : 100 - s.total) });
}
