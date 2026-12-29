// Chart layer: the ONE time-series chart style of every metrics tab. uPlot with its default look, themed from CSS
// tokens: same axes, gridlines, font, legend (below the plot) and tooltip everywhere, one unit per axis.
// Views call chart(spec) while rendering; mountCharts() builds them after the DOM is set.
import uPlot from "../vendor/uplot/uPlot.esm.js";
import { html, toString } from "./html.js";
import * as f from "./format.js";

let pending = [];
let live = []; // { u (uPlot), el, spec, kind, labels }
let kept = new Map();
let seq = 0;

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const alpha = (c, a) => (c.startsWith("hsl(") && !c.includes("/") ? c.replace(/\)$/, ` / ${a})`) : c);
const trim = (n, d = 2) => String(Number(n.toFixed(d)));

/** Axis tick formatter for a unit; `max` is the axis maximum, so one axis never mixes ms and s. */
export function axisFormat(unit, max = 0) {
  switch (unit) {
    case "ms": return max >= 1000 ? (v) => `${trim(v / 1000)} s` : (v) => `${Math.round(v)} ms`;
    case "usd": return (v) => (v >= 1000 ? f.usd(v) : `$${Number.isInteger(v) ? v : v.toFixed(2)}`);
    case "tokens": return (v) => (v >= 1e6 ? `${trim(v / 1e6, 1)}M` : v >= 1e3 ? `${trim(v / 1e3, 1)}k` : String(Math.round(v)));
    case "pct": return (v) => `${trim(v, 1)}%`;
    default: return (v) => f.int(v);
  }
}

/** Exact value (tooltip) in the same unit family as the axis. */
export function valueFormat(unit) {
  return { ms: f.ms, usd: f.usd, tokens: f.tokens, pct: (v) => f.pct(v, 1), count: f.int }[unit] || f.int;
}

const hhmm = () => new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const mday = () => new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });

/** Locale-aware time tick for `t` (unix s) at tick step `incr` (s): "15:00" within a day, "Nov 20" at midnight and for day steps. */
export function timeTick(t, incr) {
  const d = new Date(t * 1000);
  return incr >= 86400 || (d.getHours() === 0 && d.getMinutes() === 0) ? mday().format(d) : hhmm().format(d);
}

const tipTime = (t, bucket) => {
  const d = new Date(t * 1000);
  return bucket >= 86400 ? mday().format(d) : `${mday().format(d)}, ${hhmm().format(d)}`;
};

/** Indices of values with no neighbour to draw a line to: uPlot draws them as points. */
export function isolatedPoints(data) {
  const out = [];
  data.forEach((v, i) => { if (v != null && data[i - 1] == null && data[i + 1] == null) out.push(i); });
  return out;
}

const hasData = (spec) => spec.x.length > 0 && spec.series.some((s) => s.data.some((v) => v != null));

/**
 * spec: { kind:'line'|'area'|'stacked', x:number[] (unix s), unit:'ms'|'count'|'usd'|'tokens'|'pct',
 *         series:[{label, data, unit?, color?, dash?}], height?, aria?, legend? }
 * A series with another unit than spec.unit gets the right axis. No values at all: "Not enough data yet".
 */
export function chart(spec) {
  if (!hasData(spec)) {
    return html`<div class="chart chart-empty" data-kc-chart="empty"><p class="muted text-sm">Not enough data yet</p></div>`;
  }
  const id = `c${++seq}`;
  pending.push({ id, spec });
  return html`<div class="chart ${spec.height && spec.height < 160 ? "chart-sm" : ""}" id="${id}" data-kc-chart="${spec.kind}" role="img"
    aria-label="${spec.aria || spec.series.map((s) => s.label).join(", ")}"></div>
    ${spec.legend === false ? "" : html`<div class="legend">${spec.series.map((s, i) => html`<span><i data-bg="${s.color || `var(--viz-${(i % 6) + 1})`}"></i>${s.label}</span>`)}</div>`}`;
}

/** Charts waiting for mountCharts() (tests: every chart element comes from chart()). */
export const pendingCharts = () => pending.map((p) => p.id);

export function destroyCharts() { live.forEach((c) => c.u.destroy()); live = []; pending = []; kept = new Map(); }

/** Quiet refresh (app.js `patch`): the DOM patch kept these chart elements (new chart id -> element already drawn). */
export const keepCharts = (map) => { map.forEach((el, id) => kept.set(id, el)); };

const COUNT_INCRS = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1e3, 2e3, 2500, 5e3, 1e4, 2e4, 5e4, 1e5, 2e5, 5e5, 1e6, 2e6, 5e6, 1e7];

/** uPlot options for a spec (pure; `theme`: { colors, grid, muted, font }). */
export function chartOptions(spec, width, theme) {
  const { colors, grid, muted, font } = theme;
  const stacked = spec.kind === "stacked";
  const unitOf = (s) => s.unit || spec.unit || "count";
  const units = [...new Set(spec.series.map(unitOf))].slice(0, 2);
  const scaleOf = (s) => (units.indexOf(unitOf(s)) === 1 ? "y2" : "y");
  const series = [{}, ...spec.series.map((s, i) => {
    const color = s.color ? (s.color.startsWith("var(") ? css(s.color.slice(4, -1)) || s.color : s.color) : colors[i % colors.length];
    const base = {
      label: s.label, scale: scaleOf(s), stroke: color, width: 1.5, spanGaps: false,
      points: { show: false, size: 6, fill: color, filter: (u, si) => { const idx = isolatedPoints(u.data[si]); return idx.length ? idx : null; } },
    };
    if (spec.kind === "area" && i === 0) base.fill = alpha(color, 0.12);
    if (stacked && i === 0) base.fill = alpha(color, 0.3);
    if (s.dash) base.dash = [4, 4];
    return base;
  })];
  const axis = (scale, unit) => {
    const ax = { scale, stroke: muted, font, grid: { show: scale === "y", stroke: grid, width: 1 }, ticks: { show: false }, size: 60, space: 30,
      values: (u, vals) => {
        const max = Math.max(0, ...vals.filter((v) => v != null));
        return vals.map(axisFormat(unit, max));
      } };
    if (unit === "count") ax.incrs = COUNT_INCRS;
    if (scale === "y2") ax.side = 1;
    return ax;
  };
  const range = (u, min, max) => [0, max > 0 ? max * 1.12 : 1];
  return {
    width, height: spec.height || 220, series,
    legend: { show: false },
    cursor: { points: { size: 6 }, drag: { x: true, y: false } },
    scales: { x: { time: true }, y: { range }, ...(units[1] ? { y2: { range } } : {}) },
    // stacked: each cumulative series fills only down to the one below it, so bands never overlap and mix
    bands: stacked ? spec.series.slice(1).map((s, i) => ({ series: [i + 2, i + 1], fill: alpha(series[i + 2].stroke, 0.3) })) : [],
    axes: [
      { stroke: muted, font, grid: { stroke: grid, width: 1 }, ticks: { show: false }, space: 64,
        values: (u, splits, ax, space, incr) => splits.map((t) => timeTick(t, incr)) },
      axis("y", units[0]),
      ...(units[1] ? [axis("y2", units[1])] : []),
    ],
  };
}

/** uPlot data for a spec: stacked series become cumulative. */
function dataOf(spec) {
  if (spec.kind !== "stacked") return [spec.x, ...spec.series.map((s) => s.data)];
  const acc = new Array(spec.x.length).fill(0);
  return [spec.x, ...spec.series.map((s) => s.data.map((v, i) => (acc[i] += v ?? 0)))];
}

const theme = () => ({ colors: [1, 2, 3, 4, 5, 6].map((i) => css(`--viz-${i}`)), grid: css("--viz-grid"), muted: css("--text-muted"), font: `11px ${css("--font-mono")}` });

const labelsOf = (spec) => spec.series.map((s) => s.label).join("\n");

function build(el, spec, th) {
  const c = { el, spec, kind: spec.kind, labels: labelsOf(spec) };
  const opts = chartOptions(spec, Math.max(240, el.clientWidth), th);
  opts.plugins = [tooltip(c)];
  c.u = new uPlot(opts, dataOf(spec), el);
  live.push(c);
}

/**
 * Builds the pending charts after the DOM is set. A chart whose element was kept by a quiet refresh (`keepCharts`)
 * and has the same kind and series gets the new values in place (uPlot `setData`: no rebuild, no flicker); any
 * other pending chart is built new. Charts whose element left the page are destroyed.
 */
export function mountCharts() {
  const th = theme();
  for (const { id, spec } of pending) {
    const el = kept.get(id) || document.getElementById(id);
    if (!el) continue;
    const c = live.find((x) => x.el === el);
    if (c && c.kind === spec.kind && c.labels === labelsOf(spec)) {
      c.spec = spec;
      c.u.setData(dataOf(spec));
      continue;
    }
    if (c) { c.u.destroy(); live = live.filter((x) => x !== c); }
    build(el, spec, th);
  }
  pending = []; kept = new Map();
  live = live.filter((c) => (c.el.isConnected ? true : (c.u.destroy(), false)));
}

/** The window changed size: the drawn charts follow. */
export function resizeCharts() { live.forEach((c) => c.u.setSize({ width: Math.max(240, c.el.clientWidth), height: c.u.height })); }

/** `c.spec` is read at hover time, so a refreshed chart's tooltip shows the new values. */
function tooltip(c) {
  let tip;
  return {
    hooks: {
      init: (u) => { tip = document.createElement("div"); tip.className = "u-tooltip"; tip.style.display = "none"; u.over.appendChild(tip); },
      setCursor: (u) => {
        const { left, top, idx } = u.cursor;
        if (idx == null || left < 0) { tip.style.display = "none"; return; }
        const spec = c.spec, bucket = spec.x.length > 1 ? spec.x[1] - spec.x[0] : 0;
        const rows = toString(html`${spec.series.map((s) => html`<div>${s.label}: <b class="num">${s.data[idx] == null ? "-" : valueFormat(s.unit || spec.unit)(s.data[idx])}</b></div>`)}`);
        tip.innerHTML = `<div class="faint">${tipTime(u.data[0][idx], bucket)}</div>${rows}`;
        tip.style.display = "block";
        const x = Math.min(left + 12, u.over.clientWidth - tip.offsetWidth - 4);
        tip.style.left = `${x}px`; tip.style.top = `${Math.max(0, top - 10)}px`;
      },
    },
  };
}

export function barList(rows, { fmt = (v) => v } = {}) {
  const max = Math.max(...rows.map((r) => r.value), 1);
  return html`<div class="stack gap-2">${rows.map((r, i) => html`
    <div><div class="row-between text-sm"><span>${r.label}</span><span class="num muted">${fmt(r.value)}</span></div>
    <div class="quota-track track-thin"><div class="quota-seg" data-w="${(r.value / max) * 100}" data-bg="var(--viz-${(i % 6) + 1})"></div></div></div>`)}</div>`;
}
