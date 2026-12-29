// The searchable list of every `<select>` of the pages that are not in React (loaded by lib/select-search.js): shadcn/ui's
// Combobox opens under the field. A choice sets the select and fires `change`, so the pages' own handlers stay.
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";
import { CSPProvider } from "@base-ui/react/csp-provider";
import { Base, ComboboxContent, sameValue, useMatch } from "../plugin/ui/combobox.jsx";
import "../plugin/ui.css";

const item = (o) => ({ value: o.value, label: o.text, hint: o.dataset.hint, disabled: o.disabled });
const prompt = (o) => !o.value && (o.disabled || o.text.endsWith("…")); // "Choose a group", "Add a person…": nothing to pick
function itemsOf(el) {
  const list = (from) => [...from.children].filter((o) => o.tagName === "OPTION" && !prompt(o)).map(item);
  return el.querySelector("optgroup") ? [...el.querySelectorAll("optgroup")].map((g) => ({ value: g.label, items: list(g) })) : list(el);
}
const nameOf = (el) => (el.getAttribute("aria-label") || el.labels?.[0]?.innerText || "the list").trim();

let close = () => {};
function Picker({ el, query, done }) {
  const [text, setText] = useState(query), match = useMatch();
  const current = el.selectedOptions[0];
  const pick = (i) => {
    if (!i) return;
    done(); el.focus();
    if (el.value !== i.value) { el.value = i.value; el.dispatchEvent(new Event("change", { bubbles: true })); }
  };
  return (
    <CSPProvider disableStyleElements>
      <Base.Root open onOpenChange={(open) => { if (!open) done(); }} items={itemsOf(el)} value={current && !prompt(current) ? item(current) : null} onValueChange={pick}
        inputValue={text} onInputValueChange={(v, d) => { if (d.reason !== "item-press") setText(v); }} isItemEqualToValue={sameValue} filter={match} autoHighlight>
        <ComboboxContent label={nameOf(el)} anchor={el} finalFocus={false} />
      </Base.Root>
    </CSPProvider>
  );
}

let root, openFor = null;
/** Opens the list of `el`, or closes it when it is open. `query`: the first letter typed on the closed field. */
export function open(el, query = "") {
  const again = openFor === el;
  close();
  if (again) return;
  root ??= createRoot(document.createElement("div"));
  openFor = el;
  close = () => { openFor = null; close = () => {}; root.render(null); };
  flushSync(() => root.render(<Picker key={Math.random()} el={el} query={query} done={() => close()} />));
}
export const isOpen = () => !!openFor;
export const dismiss = () => { const el = openFor; close(); el?.focus(); };
