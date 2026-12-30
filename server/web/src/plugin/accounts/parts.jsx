import { duration } from "../../lib/format.js";
import { Badge } from "../ui/display.jsx";
import { Button } from "../ui/button.jsx";
import { show } from "./state.js";

const STATUS = {
  refresh_failing: ["Refresh failing", "warn", "refresh-alert"], needs_login: ["Needs login", "danger", "alert-triangle"],
  paused: ["Paused", "warn", "clock"], admin_disabled: ["Paused", "warn", "player-pause"],
};
export function Status({ account: a }) {
  if (a.signedOut) return <Badge tone="danger" icon="alert-circle">Signed out</Badge>;
  if (a.status === "active") return <span className="quiet-state">Active</span>;
  const [text, tone, icon] = STATUS[a.status] || [a.status, undefined, "info-circle"];
  return <Badge tone={tone} icon={icon}>{text}</Badge>;
}

export const SignInAgain = ({ account: a, ...props }) => <Button size="sm" aria-label={`Sign in again to ${a.name}`} onClick={() => show("relogin", { id: a.id })} {...props}>Sign in again</Button>;

/** One limit window: how full, where others must stop, when it resets. */
export function Meter({ window: w, limit }) {
  const over = limit != null && w.used >= limit;
  return (
    <div className="tw:grid tw:grid-cols-[3.25rem_minmax(0,7.5rem)_auto] tw:items-center tw:max-lg:grid-cols-[3.25rem_minmax(0,1fr)] tw:gap-x-2 tw:text-xs tw:text-muted-foreground"
      title={`${w.name} window: ${w.used}% used${w.resetIn != null ? `, resets in ${duration(w.resetIn)}` : ""}.${limit == null ? "" : ` The mark is where others must stop (${limit}%).`}`}>
      <span>{w.name}</span>
      <span className="tw:relative tw:h-1.5 tw:overflow-hidden tw:rounded-full tw:bg-raised">
        <span className={over ? "tw:absolute tw:inset-y-0 tw:left-0 tw:bg-destructive" : "tw:absolute tw:inset-y-0 tw:left-0 tw:bg-muted-foreground"} style={{ width: `${Math.min(100, w.used)}%` }} />
        {limit != null && <span className="tw:absolute tw:inset-y-0 tw:w-0.5 tw:bg-foreground" style={{ left: `${limit}%` }} />}
      </span>
      <span className="tnum tw:max-lg:col-span-2">{w.used}%{over && <b className="tw:text-destructive"> over the share</b>}{w.resetIn != null && <span className="tw:text-faint"> · resets {duration(w.resetIn)}</span>}</span>
    </div>
  );
}

const spentLine = (a) => `$${a.spent7d.toFixed(2)}${a.budget ? ` of $${a.budget}` : ""} spent this week`;
const NO_WINDOW = new Set(["rate_limited", "unlimited"]);
const Note = ({ children }) => <span className="tw:text-xs tw:text-muted-foreground">{children}</span>;

/** The limit that runs out first, or the price of a pay-per-token key. */
export function Quota({ account: a }) {
  if (NO_WINDOW.has(a.plan)) return <Note>No time window</Note>;
  if (a.plan === "metered") return <div className="cell-main"><span className="tnum">{a.price ? <>${a.price.in.toFixed(2)} in · ${a.price.out.toFixed(2)} out <span className="muted">per 1M tokens</span></> : <span className="muted">Pay per token</span>}</span><small>{spentLine(a)}</small></div>;
  if (!a.windows.length) return <Note>Usage not read yet</Note>;
  return <Meter window={a.windows.reduce((m, w) => (w.used > m.used ? w : m))} limit={a.limit} />;
}

export function Windows({ account: a }) {
  if (NO_WINDOW.has(a.plan)) return <Note>No time window</Note>;
  if (a.plan === "metered") return <Note>Pay per token: {spentLine(a)}</Note>;
  if (!a.windows.length) return <Note>Usage not read yet</Note>;
  return <div className="tw:flex tw:flex-col tw:gap-2">{a.windows.map((w) => <Meter key={w.name} window={w} limit={a.limit} />)}</div>;
}
