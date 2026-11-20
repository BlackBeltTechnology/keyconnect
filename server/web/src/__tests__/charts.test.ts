// L1: the shared chart helper (lib/charts.js): unit formatters, time ticks, sparse data (one point is drawn,
// no points gives "Not enough data yet"), one axis per unit.
import { describe, expect, test } from "vitest";
import { axisFormat, valueFormat, timeTick, isolatedPoints, chart, chartOptions, destroyCharts, pendingCharts } from "../lib/charts.js";
import { toString } from "../lib/html.js";

const theme = { colors: ["c1", "c2", "c3", "c4", "c5", "c6"], grid: "g", muted: "m", font: "11px mono" };
const local = (y: number, mo: number, d: number, h = 0, mi = 0) => new Date(y, mo, d, h, mi).getTime() / 1000;

describe("unit formatter", () => {
  test("ms axis switches to seconds for the whole axis: no '0 ms' next to seconds", () => {
    const fmt = axisFormat("ms", 5260);
    expect([0, 1000, 2000, 2500, 5000].map(fmt)).toEqual(["0 s", "1 s", "2 s", "2.5 s", "5 s"]);
  });
  test("ms axis below one second stays in ms", () => {
    expect([0, 200, 400, 800].map(axisFormat("ms", 820))).toEqual(["0 ms", "200 ms", "400 ms", "800 ms"]);
  });
  test("count, usd, tokens and pct axes", () => {
    expect([0, 1, 2, 1500].map(axisFormat("count", 1500))).toEqual(["0", "1", "2", "1,500"]);
    expect([0, 2.5, 10, 1500].map(axisFormat("usd", 1500))).toEqual(["$0", "$2.50", "$10", "$1.5k"]);
    expect([0, 300e3, 1.2e6].map(axisFormat("tokens", 1.2e6))).toEqual(["0", "300k", "1.2M"]);
    expect([0, 50, 100].map(axisFormat("pct", 100))).toEqual(["0%", "50%", "100%"]);
  });
  test("tooltip values keep full precision in the same unit family", () => {
    expect(valueFormat("ms")(3347.5)).toBe("3.35 s");
    expect(valueFormat("ms")(640)).toBe("640 ms");
    expect(valueFormat("usd")(2.5)).toBe("$2.50");
    expect(valueFormat("count")(1906)).toBe("1,906");
  });
});

describe("time ticks", () => {
  test("hours within a day read 15:00, local midnight reads the date", () => {
    expect(timeTick(local(2026, 10, 20, 15), 3 * 3600)).toBe("15:00");
    expect(timeTick(local(2026, 10, 20, 9, 5), 300)).toBe("09:05");
    expect(timeTick(local(2026, 10, 20), 3 * 3600)).toBe("Nov 20");
  });
  test("day steps (7d, 30d) read Nov 20, never 11/19/26", () => {
    expect(timeTick(local(2026, 10, 20, 0), 86400)).toBe("Nov 20");
    expect(timeTick(local(2026, 10, 19, 0), 7 * 86400)).not.toMatch(/\//);
  });
});

describe("sparse data", () => {
  const x = [0, 900, 1800, 2700].map((t) => t + 1.7e9);
  test("isolated values are drawn as points", () => {
    expect(isolatedPoints([null, null, 3350, null])).toEqual([2]);
    expect(isolatedPoints([3350])).toEqual([0]);
    expect(isolatedPoints([1, 2, null, 4])).toEqual([3]);
    expect(isolatedPoints([1, 2, 3])).toEqual([]);
  });
  test("one point renders a visible point (uPlot points filter returns its index, size > 0)", () => {
    const opts = chartOptions({ kind: "line", unit: "ms", x, series: [{ label: "p50", data: [null, null, 3350, null] }] }, 600, theme);
    const s = opts.series[1];
    expect(s.points.size).toBeGreaterThan(0);
    expect(s.points.filter({ data: [x, [null, null, 3350, null]] }, 1)).toEqual([2]);
  });
  test("a chart with values renders a chart element; all-null renders 'Not enough data yet'", () => {
    destroyCharts();
    const one = toString(chart({ kind: "line", unit: "ms", x, series: [{ label: "p50", data: [null, 3350, null, null] }] }));
    expect(one).toContain("data-kc-chart");
    expect(one).not.toContain("Not enough data yet");
    const none = toString(chart({ kind: "line", unit: "ms", x, series: [{ label: "p50", data: [null, null, null, null] }] }));
    expect(none).toContain("Not enough data yet");
    expect(pendingCharts()).toHaveLength(1);
    const empty = toString(chart({ kind: "line", unit: "ms", x: [], series: [{ label: "p50", data: [] }] }));
    expect(empty).toContain("Not enough data yet");
  });
});

describe("axes", () => {
  const x = [1.7e9, 1.7e9 + 900];
  test("one left axis per chart; a second unit gets its own right axis and scale", () => {
    const opts = chartOptions({ kind: "area", unit: "count", x, series: [{ label: "Requests", data: [1, 2] }, { label: "Cost", unit: "usd", data: [0.5, 1] }] }, 600, theme);
    expect(opts.series[1].scale).toBe("y");
    expect(opts.series[2].scale).toBe("y2");
    expect(opts.axes).toHaveLength(3);
    expect(opts.axes[2]).toMatchObject({ scale: "y2", side: 1 });
    expect(opts.axes[1].values(null, [0, 1, 2])).toEqual(["0", "1", "2"]);
    expect(opts.axes[2].values(null, [0, 0.5, 1])).toEqual(["$0", "$0.50", "$1"]);
  });
  test("count axes step by whole numbers only (no 0, 1, 1, 2)", () => {
    const opts = chartOptions({ kind: "stacked", unit: "count", x, series: [{ label: "a", data: [1, 2] }] }, 600, theme);
    expect(opts.axes[1].incrs.every((n: number) => Number.isInteger(n))).toBe(true);
  });
  test("every chart shares the same x axis, grid and font", () => {
    const a = chartOptions({ kind: "line", unit: "ms", x, series: [{ label: "p50", data: [1, 2] }] }, 600, theme);
    const b = chartOptions({ kind: "stacked", unit: "tokens", x, series: [{ label: "m", data: [1, 2] }] }, 600, theme);
    expect(a.axes[0].font).toBe(b.axes[0].font);
    expect(a.axes[0].grid).toEqual(b.axes[0].grid);
    expect(a.axes[0].values(null, [local(2026, 10, 20, 15)], 0, 0, 3600)).toEqual(["15:00"]);
  });
});
