// shadcn/ui Chart (registry base-nova/chart) on Recharts: stacked bars and lines over time, dots on two scales; one colour per series.
// Colours are CSS variables, so a theme change needs no redraw; no <style> element (CSP style-src 'self').
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";

const TICK = { fill: "var(--text-muted)", fontSize: 11, fontFamily: "var(--font-mono)" };

function ChartTooltipContent({ active, payload, title, format }) {
  if (!active || !payload?.length) return null;
  const rows = payload.filter((p) => p.value).reverse(), total = payload.reduce((n, p) => n + (p.value || 0), 0);
  return (
    <div data-slot="chart-tooltip" className="tw:grid tw:min-w-44 tw:gap-1 tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:p-3 tw:text-sm tw:text-foreground tw:shadow-lg">
      <span className="tw:text-xs tw:text-muted-foreground">{title(payload[0].payload.t)}</span>
      {rows.map((p) => <span key={p.dataKey} className="tw:flex tw:items-center tw:gap-2"><i className="tw:size-2 tw:shrink-0 tw:rounded-sm" style={{ background: p.fill }} /><span className="tw:grow tw:text-muted-foreground">{p.name}</span><b className="tnum tw:font-medium">{format(p.value)}</b></span>)}
      {rows.length > 1 && <span className="tw:mt-1 tw:flex tw:justify-between tw:gap-4 tw:border-0 tw:border-t tw:border-solid tw:border-border tw:pt-1"><span>Total</span><b className="tnum tw:font-semibold">{format(total)}</b></span>}
    </div>
  );
}

/** `data`: [{ t (ms), [series.id]: number }]; `series`: [{ id, label, color }], the first at the bottom. */
export const StackedBars = ({ data, series, format, axis = format, tick, title, label, height = 280 }) => (
  <div data-slot="chart" role="img" aria-label={label}>
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 0, bottom: 0, left: 0 }} barCategoryGap="18%" accessibilityLayer={false}>
        <CartesianGrid vertical={false} stroke="var(--viz-grid)" />
        <XAxis dataKey="t" tickFormatter={tick} tick={TICK} tickLine={false} axisLine={false} minTickGap={40} tickMargin={8} />
        <YAxis tickFormatter={axis} tick={TICK} tickLine={false} axisLine={false} width={56} tickCount={5} />
        <Tooltip cursor={{ fill: "var(--surface-3)", opacity: 0.5 }} content={<ChartTooltipContent title={title} format={format} />} isAnimationActive={false} />
        {series.map((s) => <Bar key={s.id} dataKey={s.id} name={s.label} stackId="a" fill={s.color} isAnimationActive={false} maxBarSize={36} />)}
      </BarChart>
    </ResponsiveContainer>
  </div>
);

function LineTooltip({ active, payload, title, format }) {
  const rows = (payload || []).filter((p) => p.value != null).sort((a, b) => b.value - a.value);
  if (!active || !rows.length) return null;
  return (
    <div data-slot="chart-tooltip" className="tw:grid tw:min-w-44 tw:gap-1 tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:p-3 tw:text-sm tw:text-foreground tw:shadow-lg">
      <span className="tw:text-xs tw:text-muted-foreground">{title(rows[0].payload.t)}</span>
      {rows.map((p) => <span key={p.dataKey} className="tw:flex tw:items-center tw:gap-2"><i className="tw:size-2 tw:shrink-0 tw:rounded-sm" style={{ background: p.stroke }} /><span className="tw:grow tw:text-muted-foreground">{p.name}</span><b className="tnum tw:font-medium">{format(p.value)}</b></span>)}
    </div>
  );
}

/** Same `data` and `series` as StackedBars, a line each; null = nothing measured then (the line goes on to the next value); a
 * single value is a dot; `dash`: a dashed line. */
export const Lines = ({ data, series, format, tick, title, label, axis = format, domain, height = 280 }) => (
  <div data-slot="chart" role="img" aria-label={label}>
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 20, bottom: 0, left: 0 }} accessibilityLayer={false}>
        <CartesianGrid vertical={false} stroke="var(--viz-grid)" />
        <XAxis dataKey="t" tickFormatter={tick} tick={TICK} tickLine={false} axisLine={false} minTickGap={40} tickMargin={8} />
        <YAxis tickFormatter={axis} domain={domain} tick={TICK} tickLine={false} axisLine={false} width={56} tickCount={5} />
        <Tooltip cursor={{ stroke: "var(--border-strong)" }} content={<LineTooltip title={title} format={format} />} isAnimationActive={false} />
        {series.map((s) => <Line key={s.id} dataKey={s.id} name={s.label} stroke={s.color} strokeWidth={2} strokeDasharray={s.dash && "4 4"} dot={data.filter((p) => p[s.id] != null).length < 2} activeDot={{ r: 4 }} connectNulls isAnimationActive={false} type="monotone" />)}
      </LineChart>
    </ResponsiveContainer>
  </div>
);

/** Round steps from 0 to a little past `max`. */
function steps(max) {
  const raw = (max * 1.1) / 4, unit = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].find((k) => k * unit >= raw) * unit;
  return Array.from({ length: Math.ceil((max * 1.1) / step) + 1 }, (_, i) => i * step);
}
const DotTooltip = ({ active, payload, x, y }) => {
  const p = active && payload?.[0]?.payload;
  return p ? (
    <div data-slot="chart-tooltip" className="tw:grid tw:min-w-44 tw:gap-1 tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:p-3 tw:text-sm tw:text-foreground tw:shadow-lg">
      <span className="tw:flex tw:items-center tw:gap-2 tw:font-medium"><i className="tw:size-2 tw:rounded-sm" style={{ background: p.color }} />{p.label}</span>
      {[[y, p.y], [x, p.x]].map(([a, v]) => <span key={a.name} className="tw:flex tw:justify-between tw:gap-4"><span className="tw:text-muted-foreground">{a.name}</span><b className="tnum tw:font-medium">{a.format(v)}</b></span>)}
    </div>) : null;
};

/** One dot per point: `points` [{ id, label, color, x, y }]; `x`, `y`: { name, format, axis? }. Names: the legend and the tooltip. */
export const Dots = ({ points, x, y, label, height = 240 }) => {
  const xs = steps(Math.max(...points.map((p) => p.x))), ys = steps(Math.max(...points.map((p) => p.y)));
  return (
    <div data-slot="chart" role="img" aria-label={`${label}: ${points.map((p) => `${p.label} ${y.format(p.y)}, ${x.format(p.x)}`).join("; ")}`}>
      <ResponsiveContainer width="100%" height={height}>
        <ScatterChart margin={{ top: 8, right: 16, bottom: 16, left: 0 }} accessibilityLayer={false}>
          <CartesianGrid stroke="var(--viz-grid)" />
          <XAxis type="number" dataKey="x" domain={[0, xs.at(-1)]} ticks={xs} tickFormatter={x.axis?.(xs.at(-1)) ?? x.format} tick={TICK} tickLine={false} axisLine={false} tickMargin={8} label={{ value: x.name, position: "insideBottom", offset: -12, ...TICK }} />
          <YAxis type="number" dataKey="y" domain={[0, ys.at(-1)]} ticks={ys} tickFormatter={y.axis?.(ys.at(-1)) ?? y.format} tick={TICK} tickLine={false} axisLine={false} width={36} />
          <Tooltip cursor={false} content={<DotTooltip x={x} y={y} />} isAnimationActive={false} />
          {points.map((p) => <Scatter key={p.id} data={[p]} isAnimationActive={false} shape={({ cx, cy }) => <circle cx={cx} cy={cy} r={7} fill={p.color} stroke="var(--surface)" strokeWidth={2} />} />)}
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
};
