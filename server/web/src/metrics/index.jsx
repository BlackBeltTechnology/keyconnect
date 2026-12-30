// The React parts of the metrics pages (loaded by lib/metrics-island.js): each keeps its root while the page is drawn again.
import { createRoot } from "react-dom/client";
import { CSPProvider } from "@base-ui/react/csp-provider";
import { Filters } from "./filters.jsx";
import { Performance } from "./performance.jsx";
import { Usage } from "./usage.jsx";
import "../plugin/ui.css";

const PARTS = { usage: Usage, filters: Filters, performance: Performance }, roots = new WeakMap();
export function draw(name, node, props) {
  const Part = PARTS[name];
  if (!roots.has(node)) roots.set(node, createRoot(node));
  roots.get(node).render(<CSPProvider disableStyleElements><Part {...props} /></CSPProvider>);
}
export function remove(node) { roots.get(node)?.unmount(); roots.delete(node); }
