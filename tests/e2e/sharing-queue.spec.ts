// WP-sharing L3: reorder the queue in the desktop view (task 8.37).
import { expect, test } from "@playwright/test";
import { fixtures, onlyDark, openDesktop, own, person } from "./sharing-desktop";

test("8.37 F207 queue of 4 + spare: edge buttons disabled, spare fixed, order after reload is the server's", async ({ page }, info) => {
  onlyDark(info);
  const fx = fixtures();
  const gift = (id: string, label: string, giver: string) => ({ gift_id: id, account_id: `acc-${id}`, account_label: label, giver: person(giver), receiver: person("Ben Miller"),
    amount: "10", unit: "pct", window_label: "week", status: "active", left_pct: 8, used_pct: 2, reset_at: null, ends_at: null });
  fx.accounts = [own("a1", "GLM Coding Plan", { sharing_enabled: false }), own("a2", "Claude Max", { sharing_enabled: false })];
  fx.gifts.received = [gift("g1", "Kenji Gemini", "Kenji Watanabe"), gift("g2", "Priya Copilot", "Priya Raman")];
  fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "own", account_id: "a2" }, { kind: "gift", gift_id: "g1" }, { kind: "gift", gift_id: "g2" }, { kind: "spare" }] };
  fx.put = (path, body) => { expect(path).toBe("/api/app/queue"); fx.queue = { items: body.items.map(({ new: _, ...q }: any) => q) }; return fx.queue; };
  await openDesktop(page, fx);

  const rows = page.locator('ol[aria-label="Your queue"] > li');
  await expect(rows).toHaveCount(5);
  await expect(rows.nth(0).getByRole("button", { name: "Move GLM Coding Plan up" })).toBeDisabled();
  await expect(rows.nth(0).getByRole("button", { name: "Move GLM Coding Plan down" })).toBeEnabled();
  await expect(rows.nth(3).getByRole("button", { name: "Move Priya Copilot down" })).toBeDisabled();
  await expect(rows.nth(3).getByRole("button", { name: "Move Priya Copilot up" })).toBeEnabled();
  await expect(rows.nth(4)).toContainText("Group's spare tokens");
  await expect(rows.nth(4).getByRole("button", { name: /^Move/ })).toHaveCount(0);

  await rows.nth(2).getByRole("button", { name: "Move Kenji Gemini up" }).click();
  await expect.poll(() => fx.writes.length).toBe(1);
  expect(fx.writes[0].body.items).toEqual([{ kind: "own", account_id: "a1" }, { kind: "gift", gift_id: "g1" }, { kind: "own", account_id: "a2" },
    { kind: "gift", gift_id: "g2" }, { kind: "spare" }]);

  await page.reload();
  const titles = ["GLM Coding Plan", "Kenji Gemini", "Claude Max", "Priya Copilot", "Group's spare tokens"];
  await expect(rows.locator(".title")).toHaveText(titles);
  expect(fx.queue.items.map((q: any) => q.account_id ?? q.gift_id ?? q.kind)).toEqual(["a1", "g1", "a2", "g2", "spare"]);
});
