// L1: a quiet refresh updates drawn charts in place (uPlot setData), never rebuilds them (test-plan F4301).
// uPlot needs a canvas, so it is replaced by a recorder here.
import { expect, test, vi } from "vitest";
import { toString } from "../lib/html.js";

const made: Array<{ el: Element; data: unknown[]; setData: ReturnType<typeof vi.fn>; destroy: ReturnType<typeof vi.fn> }> = [];
vi.mock("../vendor/uplot/uPlot.esm.js", () => ({
  default: class {
    el: Element; data: unknown[]; setData = vi.fn(); destroy = vi.fn();
    constructor(_opts: unknown, data: unknown[], el: Element) { this.el = el; this.data = data; made.push(this); }
  },
}));
const { chart, mountCharts, keepCharts, destroyCharts } = await import("../lib/charts.js");
const { morphChildren } = await import("../lib/morph.js");

const spec = (v: number, label = "Requests") => ({ kind: "area", x: [1, 2], unit: "count", series: [{ label, data: [v, v + 1] }] });
const patchTo = (root: Element, s: ReturnType<typeof spec>) => {
  const tpl = document.createElement("template");
  tpl.innerHTML = toString(chart(s));
  const kept = new Map<string, Element>();
  morphChildren(root, tpl.content, (old: Element, now: Element) => kept.set(now.id, old));
  keepCharts(kept);
  mountCharts();
};

test("same series: the drawn chart keeps its element and gets setData; other series: rebuilt; gone: destroyed", () => {
  made.length = 0;
  destroyCharts();
  const root = document.createElement("div");
  document.body.appendChild(root);
  root.innerHTML = toString(chart(spec(1)));
  mountCharts();
  const el = root.querySelector("[data-kc-chart]");
  expect(made).toHaveLength(1);

  patchTo(root, spec(5));
  expect(made).toHaveLength(1);
  expect(root.querySelector("[data-kc-chart]")).toBe(el);
  expect(made[0].setData).toHaveBeenCalledWith([[1, 2], [5, 6]]);

  patchTo(root, spec(7, "Errors"));
  expect(made).toHaveLength(2);
  expect(made[0].destroy).toHaveBeenCalled();
  expect(made[1].el).toBe(el);

  root.innerHTML = "";
  mountCharts();
  expect(made[1].destroy).toHaveBeenCalled();
});
