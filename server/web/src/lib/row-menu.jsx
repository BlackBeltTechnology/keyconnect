// The menu behind a row's "More" button on pages that are not in React (loaded by lib/row-menu.js). The items are the
// page's own hidden buttons next to it: choosing one clicks it, so the page's handlers stay.
import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";
import { CSPProvider } from "@base-ui/react/csp-provider";
import { Base, DropdownMenuContent } from "../plugin/ui/dropdown-menu.jsx";
import "../plugin/ui.css";

let root, openFor = null;
function close() { openFor?.setAttribute("aria-expanded", "false"); openFor = null; root.render(null); }

/** Opens the menu of `el`, or closes it when it is open. */
export function toggle(el) {
  root ??= createRoot(document.createElement("div"));
  if (openFor) { const again = openFor === el; close(); if (again) return; }
  openFor = el;
  el.setAttribute("aria-expanded", "true");
  const items = [...el.nextElementSibling.querySelectorAll("button")].map((b) => ({
    label: b.textContent.trim(), danger: b.matches(".btn-ghost-danger"), disabled: b.disabled, onSelect: () => { close(); el.focus(); b.click(); } }));
  const change = (open, d) => {
    if (open || !openFor || el.contains(d.event?.target)) return; // a press on the button itself: its click closes the menu
    close();
    if (d.reason === "escape-key") el.focus();
  };
  flushSync(() => root.render(
    <CSPProvider disableStyleElements>
      <Base.Root key={Math.random()} open modal={false} onOpenChange={change}><DropdownMenuContent label={el.getAttribute("aria-label")} items={items} anchor={el} /></Base.Root>
    </CSPProvider>));
}
