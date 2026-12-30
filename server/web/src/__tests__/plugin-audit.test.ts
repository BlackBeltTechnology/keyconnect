// L1: audit rows of the admin plugin in words (plugin/store.js): names instead of ids, the usual date text for times.
import { afterEach, expect, test, vi } from "vitest";
import * as store from "../plugin/store.js";

const GIFT = { gift_id: "9d1c", account_id: "a-1", giver: "u-ana", receiver: "u-ben", amount: "20", unit: "pct", ends_at: "2020-11-28T10:00:00+00:00" };
const row = (r: object) => ({ id: 1, when: "2020-11-20T10:00:00Z", who: "Ana Kovacs", source: "app", group: null, outcome: "done", before: null, after: null, ...r });
const answers: Record<string, unknown> = {
  "/groups": [{ id: "g-1", name: "platform", members: 2, ask_only: 0, admins: [], rules: {}, token: "t" }], "/groups/g-1/links": [],
  "/invite-link-max": { days: 7, lifetimes: ["1d"] },
  "/people": [["u-ana", "Ana Kovacs"], ["u-ben", "Ben Okafor"]].map(([id, name]) => ({ id, name, home: null, ask_only: [], roles: [] })),
  "/accounts": { providers: [], accounts: [{ id: "a-1", label: "Team Claude", provider: "claude", windows: [], models: [] }] }, "/gifts": [],
  "/audit": { rows: [
    row({ action: "gift.create", object: { type: "gift", id: "9d1c" }, after: GIFT }),
    row({ action: "key.revoke", object: { type: "key", id: "k-1" }, after: { name: "laptop", owner: "u-ben" } }),
    row({ action: "invite_link.create", object: { type: "invite_link", id: "l-1" }, after: { expires_at: new Date(Date.now() + 20 * 864e5).toISOString(), max_uses: 1 } }),
  ] },
};
afterEach(() => vi.unstubAllGlobals());

test("ids are names and times are dates, also on the first load", async () => {
  vi.stubGlobal("fetch", async (url: string) => {
    const path = url.replace("/kc-plugin/api", "");
    if (path === "/accounts") await new Promise((r) => setTimeout(r, 30)); // slower than the audit rows
    return { ok: path in answers, status: path in answers ? 200 : 503, json: async () => answers[path] };
  });
  await store.load();
  const [gift, key, link] = store.AUDIT as any[];
  expect(gift.subject).toBe("Ana Kovacs → Ben Okafor");
  expect(gift.after).toBe("account Team Claude; from Ana Kovacs; to Ben Okafor; amount 20; unit pct; ends Nov 28");
  expect(key.after).toBe("name laptop; owner Ben Okafor");
  expect(link.after).toMatch(/^works until [A-Z][a-z]{2} \d+; people at most 1$/);
});
