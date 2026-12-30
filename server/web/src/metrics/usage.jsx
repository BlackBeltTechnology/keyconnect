// Usage: every number, chart and row follows the same filter (person or group, time, models).
import { useState } from "react";
import * as f from "../lib/format.js";
import { cn } from "../plugin/ui/cn.js";
import { StackedBars } from "../plugin/ui/chart.jsx";
import { DataTable } from "../plugin/ui/data-table.jsx";
import { Icon } from "../plugin/ui/icon.jsx";

const VIZ = [1, 2, 3, 4, 5].map((i) => `var(--viz-${i})`);
const TOP = 5; // series with a colour of their own; the rest is "Other"
export const JOIN = { "1h": 2, "24h": 4, "7d": 6, "30d": 1 }; // server buckets per bar: 2 min, 1 h, 6 h, 1 day
export const short = (m) => m.split("/").pop();
const total = (p) => p.input + p.output + p.cache_read;
const ratio = (a, b) => (b ? a / b : null);
export const none = (v, fmt) => (v == null ? "-" : fmt(v));
const pct = (v) => f.pct(v * 100, v < 0.1 ? 1 : 0);
const METRICS = {
  cost: { label: "Cost", hint: "at list price", of: (p) => p.cost, format: (v) => f.usd(v) },
  requests: { label: "Requests", of: (p) => p.requests, format: f.int },
  tokens: { label: "Tokens", of: total, format: f.tokens },
};
const TYPES = [{ id: "cache_read", label: "From cache", color: "var(--viz-2)" }, { id: "input", label: "Input", color: "var(--viz-1)" }, { id: "output", label: "Output", color: "var(--viz-5)" }];
const SOURCES = { own: ["Own accounts", "var(--viz-1)"], gift: ["Gifts", "var(--viz-2)"], spare: ["Group's spare tokens", "var(--viz-5)"], shared: ["Shared with all groups", "var(--viz-3)"], none: ["Refused, nobody's", "var(--viz-4)"] };
/** Whose tokens: the first three always, the others once they have requests. "Everything else" is what is left of the total,
 *  so a source this page does not know can't disappear. */
function whoseTokens(d, of) {
  const rows = Object.entries(SOURCES).filter(([id]) => ["own", "gift", "spare"].includes(id) || d.sources[id]?.requests).map(([id, [label, color]]) => ({ label, color, value: of(d.sources[id]) }));
  const rest = of(d.totals) - rows.reduce((n, r) => n + r.value, 0);
  return rest > of(d.totals) * 1e-6 ? [...rows, { label: "Everything else", color: "var(--text-faint)", value: rest }] : rows; // above rounding
}

export const Panel = ({ title, sub, actions, children, flush }) => (
  <section className="panel" aria-label={title}>
    <header className="panel-head"><div><h3>{title}</h3>{sub && <div className="panel-sub">{sub}</div>}</div>{actions}</header>
    <div className={cn("panel-body", flush && "flush")}>{children}</div>
  </section>
);
export const Seg = ({ label, items, value, onChange }) => <div className="segmented tw:max-w-full tw:overflow-x-auto" role="group" aria-label={label}>{items.map(([id, text]) => <button key={id} type="button" className="tw:shrink-0 tw:whitespace-nowrap" aria-pressed={id === value} onClick={() => onChange(id)}>{text}</button>)}</div>;

/** Change against the period before; `good`: which direction is better (none: no colour). */
function Delta({ now, before, good }) {
  if (now == null || !before) return <span className="stat-delta muted">No earlier data</span>;
  const d = (now - before) / before, up = d >= 0;
  const tone = !good || Math.abs(d) < 0.005 ? "tw:text-muted-foreground" : (good === "up") === up ? "tw:text-success" : "tw:text-destructive";
  if (Math.abs(d) < 0.005) return <span className="stat-delta muted">Same as before</span>;
  return <span className={cn("stat-delta", tone)}>{up ? "+" : "-"}{f.pct(Math.abs(d) * 100)}<span className="muted"> vs before</span></span>;
}

export function Card({ label, value, sub, active, onClick }) {
  const body = <><span className="stat-label">{label}</span><span className="stat-value tw:my-1">{value}</span>{sub}</>;
  const box = "tw:flex tw:min-w-0 tw:flex-col tw:items-start tw:rounded-lg tw:border tw:border-solid tw:bg-surface tw:p-4 tw:text-start tw:text-foreground";
  return onClick
    ? <button type="button" aria-pressed={active} onClick={onClick} className={cn(box, "tw:cursor-pointer", active ? "tw:border-primary" : "tw:border-border tw:hover:border-input")}>{body}</button>
    : <div className={cn(box, "tw:border-border")}>{body}</div>;
}

/** The box of a model: filled with its colour while the chart draws it, with a tick once models are chosen. */
export const Tick = ({ on, chosen, color }) => (
  <i aria-hidden="true" className={cn("tw:flex tw:size-4 tw:shrink-0 tw:items-center tw:justify-center tw:rounded-sm tw:border tw:border-solid tw:text-surface", !on && "tw:border-input tw:bg-surface")} style={on ? { background: color, borderColor: color } : undefined}>
    {chosen > 0 && on && <Icon name="check" className="tw:size-3" />}</i>
);
const PLAIN = "tw:inline-flex tw:min-h-6 tw:cursor-pointer tw:items-center tw:gap-2 tw:border-0 tw:bg-transparent tw:p-0 tw:text-start";

/** At most five models of `shown` (in the order of `all`) get a colour. The five of `all` that come first keep theirs while others
 * are ticked; one from further down takes a free colour. `listed`: what the legend offers. The same on Usage and Performance. */
export function pickColors(all, shown) {
  const first = all.slice(0, TOP), big = shown.slice(0, TOP), free = VIZ.filter((_, i) => !big.includes(first[i])).reverse();
  return { big, color: Object.fromEntries(big.map((m) => [m, VIZ[first.indexOf(m)] ?? free.pop()])), listed: all.filter((m) => first.includes(m) || big.includes(m)) };
}

/** A model in a table: its name ticks it. */
export const modelColumn = ({ shown, chosen, color, onToggle }) => ({ id: "model", header: "Model", value: (r) => short(r.model), cell: (r) => (
  <button type="button" role="checkbox" aria-checked={chosen.includes(r.model)} title={r.model} onClick={() => onToggle(r.model)} className={cn(PLAIN, "tw:text-md tw:font-medium tw:text-foreground tw:hover:underline")}>
    <Tick on={shown.includes(r.model)} chosen={chosen.length} color={color[r.model] ?? "var(--text-faint)"} />{short(r.model)}</button>) });

/** Every item with `model` is a switch: tick any number of models. */
export const Legend = ({ items, chosen = [], onToggle }) => (
  <div className="tw:mt-3 tw:flex tw:flex-wrap tw:gap-x-4 tw:gap-y-1 tw:text-sm tw:text-muted-foreground">{items.map((s) => (s.model
    ? <button key={s.id} type="button" role="checkbox" aria-checked={chosen.includes(s.model)} onClick={() => onToggle(s.model)} className={cn(PLAIN, "tw:text-inherit tw:hover:text-foreground")}><Tick on={s.on} chosen={chosen.length} color={s.color} />{s.label}</button>
    : <span key={s.id} className="tw:inline-flex tw:min-h-6 tw:items-center tw:gap-2"><i className="tw:size-2 tw:rounded-sm" style={{ background: s.color }} />{s.label}</span>))}</div>
);

/** One bar split into shares, with a line per part. */
function Split({ parts, format }) {
  const sum = parts.reduce((n, p) => n + p.value, 0);
  return (
    <div className="tw:grid tw:gap-4">
      <div className="tw:flex tw:h-3 tw:gap-0.5 tw:overflow-hidden tw:rounded-sm">{parts.filter((p) => p.value > 0).map((p) => <i key={p.label} style={{ background: p.color, width: `${(p.value / sum) * 100}%` }} />)}</div>
      <dl className="tw:m-0 tw:grid tw:gap-2 tw:text-md">{parts.map((p) => <div key={p.label} className="tw:flex tw:items-center tw:gap-2"><dt className="tw:flex tw:grow tw:items-center tw:gap-2"><i className="tw:size-2 tw:rounded-sm" style={{ background: p.color }} />{p.label}</dt><dd className="tnum tw:m-0 tw:text-muted-foreground">{format(p.value)}</dd><dd className="tnum tw:m-0 tw:w-12 tw:text-end">{sum ? f.pct((p.value / sum) * 100) : "-"}</dd></div>)}</dl>
    </div>
  );
}

const DAYS = [1, 2, 3, 4, 5, 6, 0];
/** Weekday by hour, in the visitor's own time. */
function Busiest({ hours }) {
  const grid = {}; let max = 0;
  hours.forEach(({ t, requests }) => { const d = new Date(t), k = `${d.getDay()}-${d.getHours()}`; max = Math.max(max, (grid[k] = (grid[k] || 0) + requests)); });
  const name = (d) => new Intl.DateTimeFormat(undefined, { weekday: "short" }).format(new Date(2026, 1, 1 + d)); // 1 Feb 2026 is a Sunday
  return (
    <table className="tw:w-full tw:table-fixed tw:border-separate tw:border-spacing-0.5 tw:text-xs">
      <caption className="sr-only">Requests by weekday and hour</caption>
      <thead><tr><th className="tw:w-10"><span className="sr-only">Day</span></th>{Array.from({ length: 24 }, (_, h) => <th key={h} scope="col" className="tw:text-start tw:font-normal tw:text-muted-foreground">{h % 6 ? <span className="sr-only">{h}</span> : `${String(h).padStart(2, "0")}`}</th>)}</tr></thead>
      <tbody>{DAYS.map((d) => <tr key={d}><th scope="row" className="tw:text-start tw:font-normal tw:text-muted-foreground">{name(d)}</th>{Array.from({ length: 24 }, (_, h) => { const v = grid[`${d}-${h}`] || 0; return <td key={h} title={`${name(d)} ${String(h).padStart(2, "0")}:00, ${f.count(v, "request")}`} className="tw:h-5 tw:rounded-sm tw:p-0" style={{ background: v ? `color-mix(in srgb, var(--viz-1) ${Math.round(12 + (v / max) * 88)}%, var(--surface-2))` : "var(--surface-2)" }}><span className="sr-only">{f.int(v)}</span></td>; })}</tr>)}</tbody>
    </table>
  );
}

const time = (opt) => new Intl.DateTimeFormat(undefined, opt);
const hm = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }, day = { month: "short", day: "numeric" };

/** `data`: the answer of GET /api/web/kpi/usage; the page (views/metrics.js) loads, refreshes and filters it. */
export function Usage({ data: d, range, models, onToggle: toggle }) {
  const [metric, setMetric] = useState("cost");
  const [by, setBy] = useState("model");

  const t = d.totals, p = d.previous;
  const shown = METRICS[metric];
  // series: by model (at most five with a colour, the rest is Other) or by token type. A model keeps its colour while others
  // are ticked; one outside the top five takes a free colour.
  const all = d.models.map((x) => x.model), own = all.filter((m) => d.series[m]);
  const { big, color, listed } = pickColors(all, own), rest = own.filter((m) => !big.includes(m));
  const types = by === "type" && metric === "tokens";
  const other = rest.length ? [{ id: "other", label: `Other (${rest.length})`, color: "var(--text-faint)", models: rest }] : [];
  const series = types ? TYPES : [...big.map((m, i) => ({ id: `m${i}`, label: short(m), color: color[m], models: [m] })), ...other];
  const legend = types ? TYPES : [...listed.map((m) => ({ id: m, model: m, label: short(m), color: color[m], on: big.includes(m) })), ...other];
  const columns = modelColumns(modelColumn({ shown: own, chosen: models, color, onToggle: toggle }));
  const n = JOIN[range], first = Object.values(d.series)[0] || [];
  const bars = [];
  for (let i = 0; i < first.length; i += n) {
    const bar = { t: Date.parse(first[i].t) };
    series.forEach((s) => { bar[s.id] = 0; (types ? own : s.models).forEach((m) => d.series[m].slice(i, i + n).forEach((q) => { bar[s.id] += types ? q[s.id] : shown.of(q); })); });
    bars.push(bar);
  }
  const top = Math.max(...bars.map((b) => series.reduce((sum, s) => sum + b[s.id], 0))); // one style of number on the whole axis
  const tick = (x) => time(range === "30d" || range === "7d" ? day : hm).format(new Date(x));
  const title = (x) => time(range === "30d" ? day : { ...day, ...hm }).format(new Date(x));
  const cached = (x) => ratio(x.cache_read, x.input + x.cache_read);
  const card = (id, value, sub) => <Card label={<>{METRICS[id].label}{METRICS[id].hint && <span className="faint">{METRICS[id].hint}</span>}</>} value={value} sub={sub} active={metric === id} onClick={() => setMetric(id)} />;
  const delta = (of, good) => <Delta now={of(t)} before={of(p)} good={good} />;


  return (
    <div className="stack">
        <div className="tw:grid tw:grid-cols-2 tw:gap-4 tw:max-sm:gap-2 tw:lg:grid-cols-4">
          {card("requests", f.int(t.requests), delta((x) => x.requests))}
          {card("tokens", f.tokens(total(t)), delta(total))}
          {card("cost", f.usd(t.cost), delta((x) => x.cost))}
          <Card label="Cached input" value={none(cached(t), pct)} sub={delta(cached, "up")} />
        </div>
        <Panel title={`${shown.label} over time`} sub={types ? "By token type" : "By model"} actions={<div className="tw:flex tw:min-w-0 tw:max-w-full tw:flex-wrap tw:gap-2">
          {metric === "tokens" && <Seg label="Split by" items={[["model", "Model"], ["type", "Token type"]]} value={by} onChange={setBy} />}
          <Seg label="Show" items={["cost", "tokens", "requests"].map((id) => [id, METRICS[id].label])} value={metric} onChange={setMetric} /></div>}>
          <StackedBars data={bars} series={series} format={shown.format} axis={metric === "cost" ? (v) => (top >= 8 ? `$${f.int(v)}` : `$${v.toFixed(2)}`) : shown.format} tick={tick} title={title} label={`${shown.label} over time, ${types ? "by token type" : "by model"}`} />
          <Legend items={legend} chosen={models} onToggle={toggle} />
        </Panel>
        <div className="grid grid-2">
          <Panel title="Token types" sub="Cached input is cheaper and faster"><Split format={f.tokens} parts={TYPES.map((x) => ({ label: x.label, color: x.color, value: t[x.id] }))} /></Panel>
          <Panel title="Whose tokens" sub={metric === "cost" ? "Cost at list price" : shown.label}><Split format={shown.format} parts={whoseTokens(d, shown.of)} /></Panel>
        </div>
        <Panel title="Models" sub="Tick the models you want to see. Nothing ticked shows all." flush><DataTable caption="Models" columns={columns} rows={d.models} rowKey={(r) => r.model} sort={{ id: "cost", desc: true }} /></Panel>
        {d.hours && <Panel title="Busiest times" sub="Requests by weekday and hour, your time"><Busiest hours={d.hours} /></Panel>}
    </div>
  );
}

const num = (v) => <span className="num">{v}</span>;
function modelColumns(model) {
  const col = (id, header, value, format) => ({ id, header, right: true, value, cell: (r) => num(none(value(r), format)) });
  const requests = col("requests", "Requests", (r) => r.requests, f.int);
  const cost = { ...col("cost", "Cost", (r) => r.cost, f.usd), cell: (r) => num(<>{r.estimate && <span className="faint" title="Estimated price">about </span>}{f.usd(r.cost)}</>) };
  const each = col("each", "Per request", (r) => ratio(r.cost, r.requests), f.usdPrecise);
  return [model, requests, col("tokens", "Tokens", total, f.tokens), col("cached", "Cached input", (r) => ratio(r.cache_read, r.input + r.cache_read), pct), each, cost];
}
