// L1: "My group" for group admins, invite links and the join page (web-frontend, group-administration;
// tasks 5.1-5.5, 6.14, 8.1, 8.13). Mock API: server/web/src/api/mock.js + mock-group.js.
import { afterEach, expect, test, vi } from "vitest";
import { browser } from "../api/client.js";
import { state } from "../app.js";
import { open, text, click, byText, settle, header, openFilter, filterPopup, names, until } from "./harness";

afterEach(() => { vi.restoreAllMocks(); localStorage.clear(); });
const GA = { me: { name: "Ana Kovacs", is_group_admin: true } };
const navTexts = () => [...document.querySelectorAll(".nav-section")].map((e) => e.textContent);
const change = async (el: Element | null, value: string) => {
  (el as HTMLSelectElement).value = value;
  el!.dispatchEvent(new Event("change", { bubbles: true }));
  await settle(); await settle();
};

// ------------------------------------------------------------------ 5.1 sidebar

test("group admin sees My group · platform with Members, Accounts, Sharing rules and the role Group admin", async () => {
  await open("/metrics", GA);
  expect(navTexts()).toContain("My group · platform");
  for (const [href, label] of [["/group/members", "Members"], ["/group/accounts", "Accounts"], ["/group/sharing", "Sharing rules"]]) expect(document.querySelector(`a.nav-link[href="${href}"]`)?.textContent?.trim()).toBe(label);
  expect(document.querySelector('a.nav-link[href="/group/audit"]')).toBeNull(); // Activity is opened from Members
  expect(document.querySelector(".sidebar-foot")?.textContent).toContain("Group admin");
});

test("member sees no My group or Admin section and no admin host link", async () => {
  await open("/metrics");
  expect(navTexts()).not.toContain("My group · platform");
  expect(navTexts()).not.toContain("Admin");
  expect(document.querySelector(".sidebar-foot")?.textContent).toContain("Member");
  expect(document.querySelector('a[href*="gateway."]')).toBeNull();
});

test("admin sees the Admin section with LiteLLM admin and the role Administrator", async () => {
  await open("/metrics", { me: { is_admin: true, litellm_admin_url: "https://gateway.keyconnect.example.com/ui/" } });
  expect(navTexts()).toContain("Admin");
  expect(document.querySelector(".sidebar-foot")?.textContent).toContain("Administrator");
});

test("a member opening a group page sees Page not found", async () => {
  await open("/group/members");
  expect(text()).toContain("Page not found");
});

// ------------------------------------------------------------------ 5.2 members

test("members page lists home and ask-only members and invite links with who used them", async () => {
  await open("/group/members", GA);
  expect(document.querySelector("h1")?.textContent).toBe("Members of platform");
  expect(text()).toContain("Ben Okafor");
  expect(text()).toContain("Can ask for tokens · member of design");
  expect(text()).toContain("3 of 10");
  expect([...document.querySelectorAll("tbody tr")].find((r) => r.textContent?.includes("One person"))?.textContent).toContain("Bob Meyer"); // who used it
  expect(text()).toContain("bob.meyer@northwind.dev (not confirmed)");
  expect(text()).not.toContain("ben.okafor@northwind.dev (not confirmed)");
  // home members have no Remove; ask-only members do
  const rows = [...document.querySelectorAll("tbody tr")];
  expect(rows.find((r) => r.textContent?.includes("Ben Okafor"))?.querySelector("button")).toBeNull();
  expect(rows.find((r) => r.textContent?.includes("Sofia Brandt"))?.textContent).toContain("Remove");
});

test("Invite person: one press gives a one-person link to copy, shown once; no form, no email", async () => {
  const mock = await open("/group/members", GA);
  await click(byText("button", /Invite person/));
  const o = document.querySelector("#overlay-root");
  expect(o?.textContent).toContain("Invite someone to platform");
  expect(o?.querySelector("code")?.textContent).toMatch(/^https:\/\/keyconnect\.example\.com\/join\//);
  expect(o?.textContent).toContain("It works once");
  expect(o?.querySelector("input, select")).toBeNull();
  expect(mock.state.calls.filter((c: string) => c === "POST /api/web/invite-links")).toHaveLength(1);
  await click(byText("#overlay-root button", "Done"));
  expect(text()).not.toContain("https://keyconnect.example.com/join/");
  expect(text()).toContain("Nobody yet");
});

test("remove an ask-only member", async () => {
  const mock = await open("/group/members", GA);
  await click(byText("button", "Remove"));
  expect(document.querySelector("#overlay-root")?.textContent).toContain("Remove Sofia Brandt from platform?");
  await click(byText("#overlay-root button", "Remove from platform"));
  expect(mock.state.calls).toContain("DELETE /api/web/group/members/u-sofia");
  expect(text()).not.toContain("Sofia Brandt");
});

test("team link: Expires after offers only what the realm maximum allows; the link is shown once", async () => {
  await open("/group/members", { ...GA, maxDays: 1 });
  await click(byText("button", /Team link/));
  const opts = [...document.querySelectorAll("#ln-days option")].map((o) => o.textContent);
  expect(opts).toEqual(["1 hour", "1 day"]);
  expect(document.querySelector("#overlay-root")?.textContent).toContain("Your admin allows at most 1 day.");
  await click(byText("#overlay-root button", "Create link"));
  expect(document.querySelector("#overlay-root code")?.textContent).toMatch(/^https:\/\/keyconnect\.example\.com\/join\//);
  await click(byText("#overlay-root button", "Done"));
  expect(text()).not.toContain("/join/q8Zt3");
  await click(byText("button", "Revoke"));
  expect(byText(".badge", /Revoked/)).not.toBeNull();
});

test("Members: Remove still works while a filter is on, and the filter stays", async () => {
  const mock = await open("/group/members", GA);
  await openFilter("Role");
  await click([...filterPopup().querySelectorAll("label")].find((l) => l.textContent === "Can ask")!.querySelector("input"));
  expect(names()).toContain("Sofia Brandt");
  expect(names()).not.toContain("Ben Okafor");
  await click(document.querySelector('[data-action="ga-remove"][data-id="u-sofia"]'));
  expect(document.querySelector("#overlay-root")?.textContent).toContain("Remove Sofia Brandt from platform?");
  await click(byText("#overlay-root button", "Remove from platform"));
  expect(mock.state.calls).toContain("DELETE /api/web/group/members/u-sofia");
  expect(text()).not.toContain("Sofia Brandt");
  expect(header("Role").querySelector("button[data-active]")).not.toBeNull();
  expect(byText("button", "Clear filters")).not.toBeNull();
});

// ------------------------------------------------------------------ 5.3 / 6.14 spare order (Sharing rules)

test("spare order: strategy cards, Try first with what each person shares, live preview, save", async () => {
  const mock = await open("/group/sharing", GA);
  await settle();
  expect(document.querySelector("h1")?.textContent).toBe("Sharing rules");
  expect(text()).toContain("Whose tokens are used first");
  expect(text()).toContain("Who answers");
  expect((document.getElementById("go-s-room") as HTMLInputElement).checked).toBe(true);
  const answers = () => [...document.querySelectorAll(".oe-preview li")].find((l) => l.textContent?.includes("Answers"))?.textContent ?? "";
  await until(() => !!answers());
  expect(answers()).toMatch(/Claude Pro.*Mei Tanaka/s); // most room left
  await change(document.getElementById("go-s-expiring"), "expiring");
  await until(() => answers().includes("Max 20x"));
  expect(answers()).toMatch(/Claude Max 20x.*Ben Okafor/s); // resets first
  expect(text()).toContain("Not saved yet. The preview already uses it.");
  await change(document.querySelector('[data-change="goPin"]'), "u-mei");
  expect(text()).toContain("Shares Claude Pro");
  await change(document.querySelector('[data-change="goPin"]'), "u-ben");
  expect(text()).toContain("Shares Claude Max 20x");
  await click(byText("button", "Save order"));
  const put = mock.state.group.rules.spareOrder;
  expect(put[0]).toEqual({ key: "owner", rank: ["u-mei", "u-ben"] });
  expect(put.slice(1)).toEqual([{ key: "reset", dir: "asc" }, { key: "headroom", dir: "desc" }]);
  expect(text()).toContain("Saved. Used for the next new conversation.");
  expect(document.getElementById("toast-root")?.textContent).toBe(""); // the page shows it: no notification
});

test("spare order: only allowed keys; Try first locked when owner is not allowed", async () => {
  const rules = { highestLimit: 80, defaultLimit: 50, biggestGift: 50, leftoverMargin: 10, askExpiryDays: 7, providerHighestLimit: {},
    sortKeys: ["reset", "headroom"], spareOrder: [{ key: "reset", dir: "asc" }, { key: "headroom", dir: "desc" }] };
  await open("/group/sharing", { ...GA, groupRules: rules });
  await settle();
  expect(text()).toContain("Not allowed in this group. A realm admin can allow it.");
  await change(document.getElementById("go-s-custom"), "custom");
  const disabled = [...document.querySelectorAll("#go-add-key option")].filter((o) => (o as HTMLOptionElement).disabled).map((o) => o.textContent);
  expect(disabled).toContain("Plan type (not allowed)");
});

test("spare order: reset to default, and a 409 asks to reload", async () => {
  await open("/group/sharing", { ...GA, "PUT /api/web/group/settings": () => ({ status: 409, body: { error: { type: "keyconnect_conflict", message: "Changed by someone else, reload", code: 409 } } }) });
  await settle();
  await click(byText("button", "Reset to default"));
  expect((document.getElementById("go-s-expiring") as HTMLInputElement).checked).toBe(true);
  await click(byText("button", "Save order"));
  expect(text()).toContain("Someone else changed the rules. Reload them, then make your change again.");
});

test("preview with no account says there is no room, without a status code", async () => {
  await open("/group/sharing", { ...GA, "POST /api/web/group/preview": () => ({ status: 200, body: { choice: null, no_room: true, ranked: [], tried_first: [] } }) });
  await settle();
  expect(text()).toContain("No account can answer.");
  expect(text()).toContain("would be told there is no room");
  expect(text()).not.toMatch(/429|keyconnect_/);
});

// ------------------------------------------------------------------ 5.4 sharing and audit

test("sharing rules: default limit editable at once, bounds read-only under one note", async () => {
  const mock = await open("/group/sharing", GA);
  expect(text()).toContain("You set the first one. The others come from your realm admin.");
  expect((text().match(/come from your realm admin/g) || []).length).toBe(1);
  expect(text()).toContain("Highest limit");
  expect(text()).not.toMatch(/@northwind\.dev/); // no provider emails or credentials
  await change(document.getElementById("def-limit"), "40");
  expect(mock.state.group.rules.defaultLimit).toBe(40);
  expect((document.getElementById("def-limit") as HTMLSelectElement).value).toBe("40");
  expect(document.getElementById("toast-root")?.textContent).toBe("");
  expect([...document.querySelectorAll("#def-limit option")].at(-1)?.textContent).toBe("80%");
});

test("audit page reads in words, including the entries the page itself writes", async () => {
  await open("/group/sharing", GA);
  await change(document.getElementById("def-limit"), "40");
  await click(document.querySelector('a.nav-link[href="/group/members"]'));
  await click(byText("a", "Activity"));
  expect(document.querySelector("h1")?.textContent).toBe("Activity");
  expect(text()).toContain("Default limit changed");
  expect(text()).toContain("Joined through invite link · Ana Kovacs's link of");
  expect(text()).toContain("Most room left first");
  expect(text()).not.toMatch(/headroom|il-1|u-ana/);
});

// ------------------------------------------------------------------ 8.1 join page

const TOKEN = "q8Zt3VnR0mKa7xYc2LwP5eJh9sGd1BfU4oNiTyE6Hk";
const JOIN = { token: TOKEN, info: { group: "design", already_member: false, has_home: true } };

test("join page signed in: one click joins, the token leaves the address bar", async () => {
  const go = vi.spyOn(browser, "go").mockImplementation(() => {});
  const mock = await open(`/join/${TOKEN}`, { join: JOIN });
  expect(location.pathname).toBe("/join");
  expect(document.querySelector("h1")?.textContent).toBe("Join design");
  await click(byText("button", "Join design"));
  expect(mock.state.calls).toContain(`POST /api/web/invite-links/${TOKEN}/accept`);
  expect(go).toHaveBeenCalledWith("/metrics");
});

test("join page signed out: create an account first, or sign in, through the held link (no return URL from the request)", async () => {
  const go = vi.spyOn(browser, "go").mockImplementation(() => {});
  const mock = await open(`/join/${TOKEN}`, { join: JOIN, signedOut: true });
  expect([...document.querySelectorAll("#app button")].map((b) => b.textContent?.trim())).toEqual(["Create account", "I already have an account"]);
  await click(byText("button", "Create account"));
  expect(mock.state.calls).toContain(`POST /api/web/invite-links/${TOKEN}/hold`);
  expect(go).toHaveBeenCalledWith("/api/web/auth/login?return_to=/join&create=1");
  sessionStorage.clear();
});

test("back from signing up, a new person is in the group without another question; only once, only when asked for", async () => {
  const go = vi.spyOn(browser, "go").mockImplementation(() => {});
  const fresh = { ...JOIN, info: { ...JOIN.info, has_home: false } };
  sessionStorage.setItem("kc-join-new", "1");
  let mock = await open(`/join/${TOKEN}`, { join: fresh });
  expect(mock.state.calls).toContain(`POST /api/web/invite-links/${TOKEN}/accept`);
  expect(go).toHaveBeenCalledWith("/download?welcome"); // easy-first-sign-in: next step is the desktop app
  expect(sessionStorage.getItem("kc-join-new")).toBeNull();
  mock = await open(`/join/${TOKEN}`, { join: fresh }); // a link somebody sent: joining needs the button
  expect(mock.state.calls).not.toContain(`POST /api/web/invite-links/${TOKEN}/accept`);
  sessionStorage.setItem("kc-join-new", "1");
  mock = await open(`/join/${TOKEN}`, { join: JOIN }); // signed in to an account that has a group: asked first
  expect(mock.state.calls).not.toContain(`POST /api/web/invite-links/${TOKEN}/accept`);
  go.mockClear();
  await click(byText("button", "Join design"));
  expect(go).toHaveBeenCalledWith("/metrics"); // not a new person
});

test("join page: every invalid link shows one message", async () => {
  await open("/join/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", { join: JOIN });
  expect(text()).toContain("This invite link is invalid or has expired");
  await open("/join", { join: JOIN });
  expect(text()).toContain("This invite link is invalid or has expired");
});

test("join page: already a member", async () => {
  await open(`/join/${TOKEN}`, { join: { ...JOIN, info: { ...JOIN.info, already_member: true } } });
  expect(text()).toContain("You are already in design");
  expect(byText("button", "Join design")).toBeNull();
});

test("state is reset between tests", () => { expect(state.overlay).toBeNull(); });

test("spare order: a save answered with sorted keys (as keyconnect-api does) reads as saved and keeps the strategy", async () => {
  await open("/group/sharing", GA);
  await click(document.getElementById("go-s-room"));
  await click(byText("button", "Save order"));
  expect(text()).toContain("Saved. Used for the next new conversation.");
  expect((document.getElementById("go-s-room") as HTMLInputElement).checked).toBe(true);
});

// A4: after a save someone else beat, Reload loads their values and the next save works
test("two admins: Reload after a conflict shows the other's order, and saving works again", async () => {
  const mock = await open("/group/sharing", GA), g = mock.state.group;
  await click(document.querySelector('[data-action="ga-order-reset"]'));
  g.rules.spareOrder = [{ key: "capacity", dir: "desc" }]; g.rules.defaultLimit = 35; g.rev++;
  await click(document.querySelector('[data-action="ga-order-save"]'));
  expect(text()).toContain("Someone else changed the rules.");
  expect(document.querySelector<HTMLButtonElement>('[data-action="ga-order-save"]')!.disabled).toBe(true);
  await click(byText('[data-action="ga-order-discard"]', "Reload"));
  await until(() => (document.getElementById("def-limit") as HTMLSelectElement).value === "35");
  expect(state.ui.order.order).toEqual([{ key: "capacity", dir: "desc" }]);
  await click(document.querySelector('[data-action="ga-order-reset"]'));
  await click(document.querySelector('[data-action="ga-order-save"]'));
  expect(g.rules.spareOrder[0].key).toBe("reset");
  g.rules.defaultLimit = 40; g.rev++; // the limit: loaded at once when nothing else is being edited
  await change(document.getElementById("def-limit"), "55");
  await until(() => (document.getElementById("def-limit") as HTMLSelectElement).value === "40");
  expect(text()).toContain("They are loaded now; pick the limit again.");
  await change(document.getElementById("def-limit"), "55");
  expect(g.rules.defaultLimit).toBe(55);
});
