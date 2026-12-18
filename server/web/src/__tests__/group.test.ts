// L1: "My group" for group admins, the invitation card and the join page (web-frontend, group-administration;
// tasks 5.1-5.5, 6.14, 8.1, 8.13). Mock API: server/web/src/api/mock.js + mock-group.js.
import { afterEach, expect, test, vi } from "vitest";
import { browser } from "../api/client.js";
import { state } from "../app.js";
import { open, text, click, byText, settle } from "./harness";

afterEach(() => { vi.restoreAllMocks(); localStorage.clear(); });
const GA = { me: { name: "Ana Kovacs", is_group_admin: true } };
const navTexts = () => [...document.querySelectorAll(".nav-section")].map((e) => e.textContent);
const change = async (el: Element | null, value: string) => {
  (el as HTMLSelectElement).value = value;
  el!.dispatchEvent(new Event("change", { bubbles: true }));
  await settle(); await settle();
};

// ------------------------------------------------------------------ 5.1 sidebar

test("group admin sees My group · platform with Members, Spare order, Sharing, Audit and the role Group admin", async () => {
  await open("/metrics", GA);
  expect(navTexts()).toContain("My group · platform");
  for (const l of ["Members", "Spare order", "Sharing", "Audit"]) expect(byText("a.nav-link", l)).not.toBeNull();
  expect(byText("a.nav-link", "Members")?.getAttribute("href")).toBe("/group/members");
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

test("members page lists home and ask-only members, invitations with status and invite links", async () => {
  await open("/group/members", GA);
  expect(document.querySelector("h1")?.textContent).toBe("Members of platform");
  expect(text()).toContain("Ben Okafor");
  expect(text()).toContain("Can ask for tokens · member of design");
  expect(text()).toContain("Tomás Silva");
  expect(byText(".badge", /Invited/)).not.toBeNull();
  expect(text()).toContain("3 of 10");
  // home members have no Remove; ask-only members do
  const rows = [...document.querySelectorAll("tbody tr")];
  expect(rows.find((r) => r.textContent?.includes("Ben Okafor"))?.querySelector("button")).toBeNull();
  expect(rows.find((r) => r.textContent?.includes("Sofia Brandt"))?.textContent).toContain("Remove");
});

test("add person: empty email shows the error inside the open dialog without animating again", async () => {
  await open("/group/members", GA);
  await click(byText("button", /Add person/));
  const dialog = document.querySelector("#overlay-root .modal");
  await click(byText("#overlay-root button", "Continue"));
  expect(document.querySelector("#overlay-root")?.textContent).toContain("Enter an email like name@company.com");
  expect(document.getElementById("overlay-root")?.classList.contains("no-anim")).toBe(true);
  expect(document.querySelector("#overlay-root .modal")).not.toBeNull();
  expect(dialog).not.toBeNull();
  expect(document.getElementById("toast-root")?.textContent).toBe("");
});

test("add person: a new email gets an email invite and, with mail off, the personal link once", async () => {
  await open("/group/members", GA);
  await click(byText("button", /Add person/));
  (document.getElementById("add-email") as HTMLInputElement).value = "lea.roth@northwind.dev";
  await click(byText("#overlay-root button", "Continue"));
  expect(document.querySelector("#overlay-root")?.textContent).toContain("The link works only for lea.roth@northwind.dev");
  await click(byText("#overlay-root button", "Send invite"));
  const o = document.querySelector("#overlay-root")?.textContent || "";
  expect(o).toContain("Send this to lea.roth@northwind.dev. It works only for lea.roth@northwind.dev.");
  expect(o).toContain("https://keyconnect.example.com/join/");
  await click(byText("#overlay-root button", "Done"));
  expect(text()).not.toContain("https://keyconnect.example.com/join/");
  expect(text()).toContain("lea.roth@northwind.dev"); // listed as invited
});

test("add person: someone with another home group gets an ask-only invite", async () => {
  const mock = await open("/group/members", GA);
  await click(byText("button", /Add person/));
  (document.getElementById("add-email") as HTMLInputElement).value = "priya.nair@northwind.dev";
  await click(byText("#overlay-root button", "Continue"));
  expect(document.querySelector("#overlay-root")?.textContent).toContain("Invite Priya Nair?");
  expect(document.querySelector("#overlay-root")?.textContent).toContain("Ask-only member");
  await click(byText("#overlay-root button", "Send invitation"));
  expect(mock.state.calls).toContain("POST /api/web/group/invites");
  expect(document.querySelector("#overlay-root .modal")).toBeNull();
});

test("withdraw an invitation and remove an ask-only member", async () => {
  const mock = await open("/group/members", GA);
  await click(byText("button", "Withdraw"));
  expect(mock.state.calls).toContain("DELETE /api/web/group/invites/inv-1");
  await click(byText("button", "Remove"));
  expect(document.querySelector("#overlay-root")?.textContent).toContain("Remove Sofia Brandt from platform?");
  await click(byText("#overlay-root button", "Remove from platform"));
  expect(mock.state.calls).toContain("DELETE /api/web/group/members/u-sofia");
  expect(text()).not.toContain("Sofia Brandt");
});

test("new invite link: Expires after offers only what the realm maximum allows; the link is shown once", async () => {
  await open("/group/members", { ...GA, maxDays: 1 });
  await click(byText("button", /New invite link/));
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

// ------------------------------------------------------------------ 5.3 / 6.14 spare order

test("spare order: strategy cards, Try first with what each person shares, live preview, save", async () => {
  const mock = await open("/group/order", GA);
  await settle();
  expect(document.querySelector("h1")?.textContent).toBe("Spare order");
  expect((document.getElementById("go-s-room") as HTMLInputElement).checked).toBe(true);
  expect(text()).toContain("Claude Max 20x, owned by Ben Okafor, answers.");
  await change(document.getElementById("go-s-expiring"), "expiring");
  expect(text()).toContain("Not saved yet. The preview already uses it.");
  await change(document.querySelector('[data-change="goPin"]'), "u-mei");
  expect(text()).toContain("Shares no account, so this changes nothing");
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
  await open("/group/order", { ...GA, groupRules: rules });
  await settle();
  expect(text()).toContain("Not allowed in this group. A realm admin can allow it.");
  await change(document.getElementById("go-s-custom"), "custom");
  const disabled = [...document.querySelectorAll("#go-add-key option")].filter((o) => (o as HTMLOptionElement).disabled).map((o) => o.textContent);
  expect(disabled).toContain("Plan type (not allowed)");
});

test("spare order: reset to default, and a 409 asks to reload", async () => {
  await open("/group/order", { ...GA, "PUT /api/web/group/settings": () => ({ status: 409, body: { error: { type: "keyconnect_conflict", message: "Changed by someone else, reload", code: 409 } } }) });
  await settle();
  await click(byText("button", "Reset to default"));
  expect((document.getElementById("go-s-expiring") as HTMLInputElement).checked).toBe(true);
  await click(byText("button", "Save order"));
  expect(text()).toContain("Someone else changed the order. Reload to see it, then make your change again.");
});

test("preview with no account says there is no room, without a status code", async () => {
  await open("/group/order", { ...GA, "POST /api/web/group/preview": () => ({ status: 200, body: { choice: null, no_room: true, ranked: [], tried_first: [] } }) });
  await settle();
  expect(text()).toContain("No account can answer.");
  expect(text()).toContain("would be told there is no room");
  expect(text()).not.toMatch(/429|keyconnect_/);
});

// ------------------------------------------------------------------ 5.4 sharing and audit

test("sharing page: default limit editable at once, bounds read-only under one note, gifts and asks", async () => {
  const mock = await open("/group/sharing", GA);
  expect(text()).toContain("You set the default limit. Your realm admin sets the bounds below.");
  expect((text().match(/Your realm admin sets the bounds below/g) || []).length).toBe(1);
  expect(text()).toContain("Highest limit");
  expect(text()).toContain("Ben Okafor → Mei Tanaka");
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
  await click(byText("a.nav-link", "Audit"));
  expect(text()).toContain("Default limit changed");
  expect(text()).toContain("Joined through invite link · Ana Kovacs's link of");
  expect(text()).toContain("Most room left first");
  expect(text()).not.toMatch(/headroom|il-1|inv-1|u-ana/);
});

// ------------------------------------------------------------------ 5.5 invitation card

const CARD = [{ id: "inv-9", group: { id: "g-design", name: "design" }, inviter: "Kenji Sato", home_group: "platform", expires_at: "2025-11-24T12:00:00Z" }];

test("invitation card on every page with Join and No thanks", async () => {
  const mock = await open("/metrics", { invitationCards: CARD });
  const card = document.querySelector("section.invite");
  expect(card?.textContent?.replace(/\s+/g, " ")).toContain("Kenji Sato invites you to join design as an ask-only member. You can ask design members for tokens; your keys and accounts stay in platform.");
  expect(byText("section.invite button", "Join")).not.toBeNull();
  await click(byText("a.nav-link", "API access"));
  expect(document.querySelector("section.invite")).not.toBeNull();
  await click(byText("section.invite button", "Join"));
  expect(mock.state.calls).toContain("POST /api/web/invites/inv-9/accept");
  expect(document.querySelector("section.invite")).toBeNull();
  expect(text()).toContain("You joined design as an ask-only member");
});

test("No thanks declines the invitation", async () => {
  const mock = await open("/metrics", { invitationCards: CARD });
  await click(byText("section.invite button", "No thanks"));
  expect(mock.state.calls).toContain("POST /api/web/invites/inv-9/decline");
  expect(document.querySelector("section.invite")).toBeNull();
});

// ------------------------------------------------------------------ 8.1 join page

const TOKEN = "q8Zt3VnR0mKa7xYc2LwP5eJh9sGd1BfU4oNiTyE6Hk";
const JOIN = { token: TOKEN, info: { group: "design", kind: "link", already_member: false, email_matches: null } };

test("join page signed in: one click joins, the token leaves the address bar", async () => {
  const go = vi.spyOn(browser, "go").mockImplementation(() => {});
  const mock = await open(`/join/${TOKEN}`, { join: JOIN });
  expect(location.pathname).toBe("/join");
  expect(document.querySelector("h1")?.textContent).toBe("Join design");
  await click(byText("button", "Join design"));
  expect(mock.state.calls).toContain(`POST /api/web/invite-links/${TOKEN}/accept`);
  expect(go).toHaveBeenCalledWith("/metrics");
});

test("join page signed out: sign in or create an account, through the held link (no return URL from the request)", async () => {
  const go = vi.spyOn(browser, "go").mockImplementation(() => {});
  const mock = await open(`/join/${TOKEN}`, { join: JOIN, signedOut: true });
  expect(text()).toContain("Sign in to join");
  await click(byText("button", "I don't have an account"));
  await click(byText("button", "Create an account"));
  expect(mock.state.calls).toContain(`POST /api/web/invite-links/${TOKEN}/hold`);
  expect(go).toHaveBeenCalledWith("/api/web/auth/login?return_to=/join&create=1");
});

test("join page: every invalid link shows one message", async () => {
  await open("/join/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", { join: JOIN });
  expect(text()).toContain("This invite link is invalid or has expired");
  await open("/join", { join: JOIN });
  expect(text()).toContain("This invite link is invalid or has expired");
});

test("join page: already a member, and a personal link for another email", async () => {
  await open(`/join/${TOKEN}`, { join: { ...JOIN, info: { ...JOIN.info, already_member: true } } });
  expect(text()).toContain("You are already in design");
  await open(`/join/${TOKEN}`, { join: { ...JOIN, info: { ...JOIN.info, kind: "personal", email_matches: false } } });
  expect(text()).toContain("This invite is for another email address");
  expect(byText("button", "Join design")).toBeNull();
});

test("state is reset between tests", () => { expect(state.overlay).toBeNull(); });

test("spare order: a save answered with sorted keys (as keyconnect-api does) reads as saved and keeps the strategy", async () => {
  await open("/group/order", GA);
  await click(document.getElementById("go-s-room"));
  await click(byText("button", "Save order"));
  expect(text()).toContain("Saved. Used for the next new conversation.");
  expect((document.getElementById("go-s-room") as HTMLInputElement).checked).toBe(true);
});
