// Performance, built like Usage: number cards that choose the big chart, then the chosen models against each
// other in three graphs (own measurements and Artificial Analysis' numbers), account kept, and the table.
import { useState } from "react";
import * as f from "../lib/format.js";
import { Dots, Lines, StackedBars } from "../plugin/ui/chart.jsx";
import { DataTable } from "../plugin/ui/data-table.jsx";
import { ModelSelect } from "./filters.jsx";
import { Card, JOIN, Legend, Panel, Seg, modelColumn, none, pickColors, short } from "./usage.jsx";

const speed = (v) => `${Math.round(v)} tok/s`;
/** One unit for the whole axis: seconds as soon as the highest value has them. */
const msAxis = (max) => (v) => (max < 1000 ? `${Math.round(v)} ms` : `${(v / 1000).toFixed(max < 5000 ? 1 : 0)} s`);
/** `over`: all models together (p50, p95). */
const OURS = [
  { id: "latency", title: "Whole answer", format: f.ms, axis: msAxis, over: "latency_over_time" },
  { id: "ttft", title: "First token", format: f.ms, axis: msAxis, over: "ttft_over_time" },
  { id: "speed", title: "Output speed", format: speed },
];
const whole = (v) => `${Math.round(v)}`;
/** The comparison: `x` is better when small, `y` when big, so the best model is always top left. `a`: Artificial Analysis. */
const SMART = { name: "Intelligence", format: whole, of: (_, a) => a?.intelligence_index };
const GRAPHS = [
  { title: "Speed", best: "starts soon, writes fast", x: { name: "First token", format: f.ms, axis: msAxis, of: (m) => m.ttft_p50_ms }, y: { name: "Tokens per second", format: whole, of: (m) => m.output_speed_p50_tps } },
  { title: "Smart or fast", best: "smart and quick", x: { name: "Whole answer", format: f.ms, axis: msAxis, of: (m) => m.latency_p50_ms }, y: SMART },
  { title: "Smart or cheap", best: "smart and cheap", x: { name: "Price of 1M output tokens", format: f.usd, axis: () => (v) => `$${v}`, of: (_, a) => a?.price_output_per_mtok }, y: SMART },
];
const CAUSE = { provider_quota: ["Provider's limit reached", "var(--viz-1)"], keyconnect_no_room: ["No room on any account", "var(--viz-4)"], key_limit: ["API key limit reached", "var(--viz-5)"], overloaded: ["Provider overloaded", "var(--viz-2)"], request_error: ["Wrong request", "var(--viz-3)"] };
const mean = (list) => (list.length ? list.reduce((a, b) => a + b, 0) / list.length : null);
const sum = (list) => list.reduce((a, b) => a + b, 0);
const known = (points, key = "v") => points.map((p) => p[key]).filter((v) => v != null);

/** Chart rows from server points: `series` [{ id, points, key? }], `n` buckets joined by `how`. */
function joined(series, n, how) {
  const first = series[0]?.points || [], out = [];
  for (let i = 0; i < first.length; i += n) out.push({ t: Date.parse(first[i].t), ...Object.fromEntries(series.map((s) => [s.id, how(known(s.points.slice(i, i + n), s.key))])) });
  return out;
}

const Nothing = ({ children }) => <div className="empty"><p className="muted">{children}</p></div>;

/** `data`: GET /api/web/kpi/performance and /reliability in one, plus `insight` (model-insight) and `filters`; `models`: the ticked ones. */
export function Performance({ data: d, range, models, onModels, onToggle }) {
  const [metric, setMetric] = useState("latency");
  const [by, setBy] = useState("model");
  const measured = d.models.map((m) => m.model), all = [...new Set([...(d.filters?.models || []), ...measured])];
  const shown = all.filter((m) => measured.includes(m) && (!models.length || models.includes(m))), { big, color, listed } = pickColors(all, shown);
  const insight = Object.fromEntries((d.insight?.models || []).map((a) => [a.model, a]));
  const rows = big.map((model) => ({ model, perf: d.models.find((m) => m.model === model), aa: insight[model] }));

  const n = JOIN[range], day = { month: "short", day: "numeric" }, hm = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
  const time = (o) => (t) => new Intl.DateTimeFormat("en-US", o).format(new Date(t));
  const tick = time(range === "30d" || range === "7d" ? day : hm), title = time(range === "30d" ? day : { ...day, ...hm });

  const errors = metric === "errors", now = OURS.find((m) => m.id === metric), together = by === "all" && !!now?.over;
  const causes = d.errors_over_time.map((s) => ({ id: s.name, label: CAUSE[s.name]?.[0] || s.name, color: CAUSE[s.name]?.[1] || "var(--text-faint)", points: s.points }));
  const lines = together
    ? [{ id: "p50", label: "Typical request", color: "var(--viz-1)", points: d[now.over] }, { id: "p95", label: "Slowest 5% start here", color: "var(--viz-2)", dash: true, points: d[now.over], key: "p95" }]
    : now ? big.filter((m) => d.by_model[metric][m]).map((m, i) => ({ id: `m${i}`, label: short(m), color: color[m], points: d.by_model[metric][m] })) : [];
  const drawn = lines.filter((s) => known(s.points, s.key).length), data = joined(drawn, n, mean), top = Math.max(0, ...data.flatMap((r) => drawn.map((s) => r[s.id] ?? 0)));
  const name = errors ? "Errors over time" : `${now.title} over time`, sub = errors ? "By cause" : together ? "All of these models together" : "Typical request per model";
  const kept = [{ id: "kept", label: "Same account", color: "var(--viz-1)", points: d.sticky_over_time || [] }];

  const card = (id, label, value, below) => <Card label={label} value={value} sub={<span className="stat-delta muted">{below}</span>} active={metric === id} onClick={() => setMetric(id)} />;
  const slowest = (v) => (v == null ? "No data" : `slowest 5%: over ${f.ms(v)}`);
  const failed = `${f.int(d.errors)} ${d.errors === 1 ? "error" : "errors"}${d.failover_count == null ? "" : `, ${f.int(d.failover_count)} saved by another account`}`;
  const graphs = GRAPHS.map((g) => ({ ...g, points: rows.map((r) => ({ id: r.model, label: short(r.model), color: color[r.model], x: g.x.of(r.perf, r.aa), y: g.y.of(r.perf, r.aa) })).filter((q) => q.x != null && q.y != null) })).filter((g) => g.points.length);
  const legend = listed.map((m) => ({ id: m, model: m, label: short(m), color: color[m], on: big.includes(m) }));

  return (
    <div className="stack">
      <div className="tw:grid tw:grid-cols-2 tw:gap-4 tw:max-sm:gap-2 tw:lg:grid-cols-4">
        {card("latency", "Whole answer", none(d.latency_p50_ms, f.ms), slowest(d.latency_p95_ms))}
        {card("ttft", "First token", none(d.ttft_p50_ms, f.ms), slowest(d.ttft_p95_ms))}
        {card("speed", "Output speed", none(d.output_speed_p50_tps, (v) => <>{Math.round(v)}<small>tok/s</small></>), "typical request")}
        {card("errors", "Success rate", none(d.success_rate, (v) => f.pct(v * 100, 1)), failed)}
      </div>
      <Panel title={name} sub={sub} actions={<div className="tw:flex tw:min-w-0 tw:max-w-full tw:flex-wrap tw:gap-2">
        {now?.over && <Seg label="Split by" items={[["model", "Model"], ["all", "Typical and slowest"]]} value={by} onChange={setBy} />}
        <Seg label="Show" items={[...OURS.map((m) => [m.id, m.title]), ["errors", "Errors"]]} value={metric} onChange={setMetric} /></div>}>
        {errors
          ? sum(causes.flatMap((s) => known(s.points))) === 0 ? <Nothing>No errors in this time range.</Nothing>
            : <><StackedBars data={joined(causes, n, sum)} series={causes} format={f.int} tick={tick} title={title} label={`${name}, by cause`} /><Legend items={causes} /></>
          : drawn.length === 0 ? <Nothing>Not enough data yet</Nothing>
            : <Lines data={data} series={drawn} format={now.format} axis={now.axis?.(top) ?? now.format} tick={tick} title={title} label={`${name}, ${together ? "all models" : "by model"}`} />}
        {!errors && (together ? <Legend items={drawn} /> : <Legend items={legend} chosen={models} onToggle={onToggle} />)}
      </Panel>
      {graphs.length > 0 && <Panel title="Compare models" sub={shown.length > big.length ? "The first five of the chosen models. Top left is best." : "Top left is best."} actions={<ModelSelect ids={all} value={models} onChange={onModels} />}>
        <div className="tw:grid tw:gap-x-6 tw:gap-y-8 tw:lg:grid-cols-3">{graphs.map((g) => (
          <div key={g.title} className="tw:min-w-0"><h4 className="tw:m-0 tw:text-md tw:font-medium">{g.title}</h4><p className="tw:mt-0 tw:mb-3 tw:text-xs tw:text-muted-foreground">Best: {g.best}</p>
            <Dots points={g.points} x={g.x} y={g.y} label={`${g.title}, by model`} /></div>))}</div>
        <Legend items={legend} chosen={models} onToggle={onToggle} />
        {rows.some((r) => r.aa) && <p className="tw:mt-3 tw:mb-0 tw:text-xs tw:text-muted-foreground">Intelligence and prices: <a href={d.insight.attribution_url} target="_blank" rel="noopener noreferrer">{d.insight.attribution}</a>. Speeds are your own.</p>}
      </Panel>}
        <Panel title="Kept on the same account" sub="Share of requests; it keeps the provider's cache warm">
          {known(kept[0].points).length ? <Lines data={joined(kept, n, (v) => (v.length ? mean(v) * 100 : null))} series={kept} format={(v) => f.pct(v, 0)} domain={[0, 100]} tick={tick} title={title} label="Kept on the same account over time" height={200} /> : <Nothing>Not enough data yet</Nothing>}</Panel>
      {d.models.length > 0 && <Panel title="Models" sub="Tick the models you want to see. Nothing ticked shows all." flush>
        <DataTable caption="Performance by model" columns={columns(modelColumn({ shown, chosen: models, color, onToggle }))} rows={d.models} rowKey={(r) => r.model} /></Panel>}
    </div>
  );
}

const room = (r) => (r.unit === "usd" ? f.usd(r.room) : r.unit === "slot" ? `${r.room} slots` : `${Math.round(r.room)}%`);
function columns(model) {
  const col = (id, header, format) => ({ id, header, right: true, value: (r) => r[id], cell: (r) => <span className="num">{none(r[id], format)}</span> });
  return [model, col("latency_p50_ms", "Whole answer", f.ms), col("ttft_p50_ms", "First token", f.ms), col("ttft_p95_ms", "First token, slowest 5%", f.ms), col("output_speed_p50_tps", "Output speed", speed),
    { id: "room", header: "Your room", value: (r) => r.room.map((x) => x.label).join(", "), cell: (r) => (r.room.length ? <div className="cell-main">{r.room.map((x) => <small key={x.account_id} className="nowrap">{x.label}: <b className="num">{room(x)}</b></small>)}</div> : <span className="faint">No account</span>) }];
}
