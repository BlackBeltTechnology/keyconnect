// L1: the table of the plain pages (lib/tables.js) follows a list that the page changes in place (plugin/store.js does).
import { expect, test } from "vitest";
import { until } from "./harness";
import { table } from "../components/ui.js";
import { toString } from "../lib/html.js";
import { placeTables } from "../lib/tables.js";

test("a row removed from the same list leaves the table", async () => {
  const rows = [{ id: "a", name: "opus" }, { id: "b", name: "flash" }];
  const box = document.createElement("div");
  document.body.replaceChildren(box);
  const draw = () => { box.innerHTML = toString(table({ caption: "Short names", rows, columns: [{ label: "Name", render: (r: any) => r.name }] })); placeTables(); };
  const names = () => [...box.querySelectorAll("tbody tr")].map((r) => r.textContent);
  draw();
  await until(() => !!box.querySelector(".island"));
  expect(names()).toEqual(["opus", "flash"]);
  rows.splice(0, 1);
  draw();
  expect(names()).toEqual(["flash"]);
});
