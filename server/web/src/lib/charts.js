// Chart layer. Time series use uPlot (fast canvas time-series renderer), themed from CSS tokens.
// Views call chart(spec) while rendering; mountCharts() builds them after the DOM is set.
import uPlot from "../vendor/uplot/uPlot.esm.js";
import { html, toString } from "./html.js";

let pending = [];
let live = [];
let seq = 0;

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const vizColors = () => [1, 2, 3, 4, 5, 6].map((i) => css(`--viz-${i}`));
const alpha = (c, a) => (c.startsWith("hsl(") && !c.includes("/") ? c.replace(/\)$/, ` / ${a})`) : c);

/** spec: { kind:'line'|'area'|'stacked'|'bars', x:number[] (unix s), series:[{label, data, color?}], unit?, height? , fmt? } */
export function chart(spec) {
  const id = `c${++seq}`;
  pending.push({ id, spec });
  return html`<div class="chart ${spec.height && spec.height < 160 ? "chart-sm" : ""}" id="${id}" role="img"
    aria-label="${spec.aria || spec.series.map((s) => s.label).join(", ")}"></div>
    ${spec.legend === false ? "" : html`<div class="legend">${spec.series.map((s, i) => html`<span><i data-bg="${s.color || `var(--viz-${(i % 6) + 1})`}"></i>${s.label}</span>`)}</div>`}`;
}

export function destroyCharts() { live.forEach((u) => u.destroy()); live = []; }

export function mountCharts() {
  const colors = vizColors();
  const grid = css("--viz-grid"), muted = css("--text-muted"), font = `11px ${css("--font-mono")}`;
  for (const { id, spec } of pending) {
    const el = document.getElementById(id);
    if (!el) continue;
    const width = Math.max(240, el.clientWidth);
    const height = spec.height || 220;
    const fmt = spec.fmt || ((v) => v);
    const stacked = spec.kind === "stacked";
    let data = [spec.x, ...spec.series.map((s) => s.data)];
    if (stacked) {
      const acc = new Array(spec.x.length).fill(0);
      data = [spec.x, ...spec.series.map((s) => s.data.map((v, i) => (acc[i] += v)))];
    }
    const series = [{}, ...spec.series.map((s, i) => {
      const color = s.color ? css(s.color.replace(/^var\((.*)\)$/, "$1")) || s.color : colors[i % colors.length];
      const base = { label: s.label, stroke: color, width: 1.5, points: { show: false }, value: (u, v) => (v == null ? "-" : fmt(v)) };
      if (spec.kind === "area" || stacked) base.fill = alpha(color, stacked ? 0.35 : 0.16);
      if (spec.kind === "bars") { base.paths = uPlot.paths.bars({ size: [0.7, 40] }); base.fill = alpha(color, 0.8); base.width = 0; }
      if (s.dash) base.dash = [4, 4];
      return base;
    })];
    if (stacked) {
      // cumulative bands: draw the largest first so lower bands stay visible on top
      const s = series.slice(1).reverse(), d = data.slice(1).reverse();
      series.splice(1, s.length, ...s); data = [data[0], ...d];
    }
    const opts = {
      width, height, series,
      legend: { show: false },
      cursor: { points: { size: 6 }, drag: { x: true, y: false } },
      scales: { x: { time: true }, y: { range: (u, min, max) => [0, max * 1.12 || 1] } },
      axes: [
        { stroke: muted, grid: { stroke: grid, width: 1 }, ticks: { show: false }, font },
        { stroke: muted, grid: { stroke: grid, width: 1 }, ticks: { show: false }, font, size: 56, values: (u, vals) => vals.map((v) => fmt(v)) },
      ],
      plugins: [tooltip(spec, fmt)],
    };
    const u = new uPlot(opts, data, el);
    live.push(u);
  }
  pending = [];
}

function tooltip(spec, fmt) {
  let tip;
  return {
    hooks: {
      init: (u) => { tip = document.createElement("div"); tip.className = "u-tooltip"; tip.style.display = "none"; u.over.appendChild(tip); },
      setCursor: (u) => {
        const { left, top, idx } = u.cursor;
        if (idx == null || left < 0) { tip.style.display = "none"; return; }
        const t = new Date(u.data[0][idx] * 1000);
        const rows = toString(html`${spec.series.map((s) => html`<div>${s.label}: <b class="num">${s.data[idx] == null ? "-" : fmt(s.data[idx])}</b></div>`)}`);
        tip.innerHTML = `<div class="faint">${t.toLocaleString("en-GB", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</div>${rows}`;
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

