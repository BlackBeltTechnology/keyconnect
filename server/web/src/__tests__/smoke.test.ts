// L1 exemplar for the web client: vitest + jsdom, render into the document and assert. Copy this shape.
import { beforeEach, expect, test } from "vitest";

beforeEach(() => {
  document.body.innerHTML = '<main id="app"></main>';
});

test("entry module renders into #app", async () => {
  await import("../main.js");
  expect(document.getElementById("app")?.textContent).toBe("KeyConnect");
  expect(document.querySelector("h1")).not.toBeNull();
});
