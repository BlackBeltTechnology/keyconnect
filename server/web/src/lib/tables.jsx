// The React part of lib/tables.js: draws one noted table with plugin/ui/data-table.jsx. Cells stay the page's own escaped
// markup (html.js), so its buttons and selects keep working through the page's handlers.
import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";
import { CSPProvider } from "@base-ui/react/csp-provider";
import { DataTable } from "../plugin/ui/data-table.jsx";
import { toString } from "./html.js";
import "../plugin/ui.css";

const roots = new WeakMap(), box = document.createElement("template");
const textOf = (markup) => { box.innerHTML = markup.replace(/></g, "> <"); return box.content.textContent.replace(/\s+/g, " ").trim(); };
const cell = (c) => (r) => toString([c.render ? c.render(r) : r[c.key]]);
const ACTIONS = new Set(["", "Action"]);
const columnsOf = (columns) => columns.map((c, i) => {
  const header = c.labelText ?? String(c.label), draw = cell(c);
  return { id: `${i}`, header, html: draw, right: c.align === "right", width: c.width, filter: c.filter ?? (c.value || c.align !== "right" ? undefined : "text"),
    value: ACTIONS.has(header) ? undefined : c.value || ((r) => textOf(draw(r))) };
});

export function draw(node, { caption, columns, rows, empty, rowMain }) {
  if (!roots.has(node)) roots.set(node, createRoot(node));
  const key = (r, i) => String(r.id ?? r.user_id ?? r.person?.user_id ?? r.model ?? i);
  // a copy: the pages change their lists in place, and the table only sees a new list
  flushSync(() => roots.get(node).render(<CSPProvider disableStyleElements>
    <DataTable caption={caption} columns={columnsOf(columns)} rows={[...rows]} rowKey={key} rowLink={rowMain} empty={{ __html: toString(empty) }} /></CSPProvider>));
  // a choice the server refused goes back to the stored value
  node.querySelectorAll("td select").forEach((el) => { const i = [...el.options].findIndex((o) => o.hasAttribute("selected")); if (i >= 0 && document.activeElement !== el) el.selectedIndex = i; });
}
export function remove(node) { roots.get(node)?.unmount(); roots.delete(node); }
