// "More" buttons (`rowMenu`): the menu itself (row-menu.jsx: React, shadcn/ui) loads with the first one opened.
import { html } from "./html.js";
import { button } from "../components/ui.js";

/** A row's secondary actions behind one button; `actions`: `button()`s, a dangerous one last. */
export const rowMenu = (name, actions) => html`${button({ icon: "dots-vertical", size: "sm", variant: "ghost", title: `More actions for ${name}`, attrs: 'data-row-menu aria-haspopup="menu" aria-expanded="false"' })}<span hidden>${actions}</span>`;

document.addEventListener("click", (e) => { const el = e.target.closest?.("[data-row-menu]"); if (el) import("./row-menu.jsx").then((m) => m.toggle(el)); });
