// L1 exemplar for the web client: vitest + jsdom, the mock keyconnect-api behind fetch (harness.ts), assert on the
// rendered document. Also holds the test-plan L1 scenarios E416 (snippets) and E428 (Accounts split bar).
import { expect, test } from "vitest";
import { toolSnippets } from "../views/api.js";
import { splitBar, splitWindow } from "../views/accounts.js";
import { toString } from "../lib/html.js";
import { open, text } from "./harness";

test("signed-in user on / lands on the metrics Overview", async () => {
  await open("/");
  expect(location.pathname).toBe("/metrics");
  expect(document.querySelector("h1")?.textContent).toBe("Overview");
  expect(text()).toContain("Ana Lima");
});

// 11.14 (E416): copy-only tool snippets
test("E416 snippets: pi uses openai-responses on /v1, Claude Code has no /v1, only $KEYCONNECT_API_KEY, prefixed ids", () => {
  const s = toolSnippets("https://kc.test.example");
  expect(s.pi.code).toContain('"api": "openai-responses"');
  expect(s.pi.code).toMatch(/"baseUrl": "https:\/\/kc\.test\.example\/v1"/);
  expect(s.pi.where).toContain("~/.pi/agent/models.json");
  expect(s.claude.code).toContain("ANTHROPIC_BASE_URL=https://kc.test.example\n");
  expect(s.claude.code).not.toContain("/v1");
  expect(Object.values(s).map((t) => t.name)).toEqual(["pi", "Claude Code", "Codex", "OpenAI SDK"]);
  for (const t of Object.values(s)) {
    expect(t.code).toContain("$KEYCONNECT_API_KEY");
    expect(t.code).not.toMatch(/sk-(kc-)?[A-Za-z0-9]{6,}/);
    const ids = [...t.code.matchAll(/(?:"id": "|model=")([^"]+)"/g)].map((m) => m[1]);
    for (const id of ids) expect(id).toContain("/");
  }
});

// 11.24 (E428): Accounts tab split and value
test("E428 split: outside is the rest of the provider total; over-attribution scales down to the total", () => {
  const w = (used_pct: number, owner_pct: number, gifts_pct: number, group_pct: number) => ({ window: "5h", used_pct, owner_pct, gifts_pct, group_pct, outside_pct: 0, reset_at: null });
  expect(splitWindow(w(40, 20, 6, 6)).outside).toBe(8);
  expect(splitWindow(w(32, 20, 6, 6)).outside).toBe(0);
  const s = splitWindow(w(30, 24, 6, 6));
  expect([s.owner, s.gifts, s.group, s.outside]).toEqual([20, 5, 5, 0]);
  expect(s.owner + s.gifts + s.group + s.outside).toBe(30);

  const account = { label: "Max", owner: { user_id: "u-ana", name: "Ana Lima" } };
  const render = (win: ReturnType<typeof w>) => {
    document.body.innerHTML = toString(splitBar(account, win, { compact: true, meId: "u-ana" }));
    return document.body.textContent?.replace(/\s+/g, " ") ?? "";
  };
  expect(render(w(40, 20, 6, 6))).toContain("Outside KeyConnect 8%");
  expect(render(w(32, 20, 6, 6))).toContain("Outside KeyConnect 0%");
  const t = render(w(30, 24, 6, 6));
  for (const part of ["You 20%", "Gifts 5%", "Group 5%", "Outside KeyConnect 0%", "30% used"]) expect(t).toContain(part);
  expect([...document.querySelectorAll(".quota-seg")].map((e) => Number((e as HTMLElement).dataset.w))).toEqual([20, 5, 5, 0]);
});
