// L1: My group "Accounts" (group-administration "Group accounts page for group admins"; subscription-accounts
// "Group accounts managed by admins", "Subscription logins as group accounts carry the provider-terms risk", "Group
// account login from the web client"; task 9.10). Approved mock: mockups/admin-surfaces/group.html "Group accounts".
import { afterEach, expect, test, vi } from "vitest";
import { open, text, click, byText, settle } from "./harness";

afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); localStorage.clear(); });
const GA = { me: { name: "Ana Kovacs", is_group_admin: true } };
const overlay = () => document.querySelector("#overlay-root")?.textContent ?? "";
// the provider sign-in dialog is React (lib/sign-in.jsx), shared with the plugin
const signIn = () => document.querySelector("[data-slot=dialog]")?.textContent ?? "";
const signInShows = (t: string) => vi.waitFor(() => expect(signIn()).toContain(t), { timeout: 5000 });
const typeUrl = (v: string) => { const el = document.getElementById("signin-url") as HTMLInputElement; Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, v); el.dispatchEvent(new Event("input", { bubbles: true })); };
const rows = () => [...document.querySelectorAll("tbody tr")];
const row = (name: string) => rows().find((r) => r.textContent?.includes(name)) ?? null;
const change = async (el: Element | null, value: string) => {
  (el as HTMLSelectElement).value = value;
  el!.dispatchEvent(new Event("change", { bubbles: true }));
  await settle(); await settle();
};
const type = (id: string, v: string) => { (document.getElementById(id) as HTMLInputElement).value = v; };

test("sidebar: My group has Members, Accounts and Sharing rules", async () => {
  await open("/metrics", GA);
  const links = [...document.querySelectorAll("a.nav-link")].map((a) => a.getAttribute("href")).filter((h) => h?.startsWith("/group/"));
  expect(links).toEqual(["/group/members", "/group/accounts", "/group/sharing"]);
  expect(document.querySelector('a.nav-link[href="/group/accounts"]')?.textContent?.trim()).toBe("Accounts");
});

test("a member opening the group Accounts page sees Page not found", async () => {
  await open("/group/accounts");
  expect(text()).toContain("Page not found");
});

test("lists group accounts, the one needing a sign-in first, with status, limit and Managed by", async () => {
  await open("/group/accounts", GA);
  expect(document.querySelector("h1")?.textContent).toBe("Accounts");
  expect([...document.querySelectorAll("main caption")].map((c) => c.textContent)).toEqual(["Group accounts", "Members' accounts", "Gifts", "Asks"]);
  expect(rows()[0].textContent).toContain("Team Claude");
  expect(rows()[0].textContent).toContain("Needs sign-in");
  expect(row("Team Claude")?.querySelector('[data-action="ga-acct-relogin"]')).not.toBeNull();
  expect(row("DeepSeek for builds")?.textContent).toContain("Paused");
  expect(row("DeepSeek for builds")?.textContent).toContain("Ben Okafor");
  expect((row("DeepSeek for builds")?.querySelector("select") as HTMLSelectElement).value).toBe("60");
  // the Sign in again slot is kept (hidden) in rows that do not need it: actions line up
  expect(row("Team OpenAI key")?.textContent).not.toContain("Sign in again");
});

test("connect an API key: name and key, saved at 100%, Managed by Ana", async () => {
  await open("/group/accounts", GA);
  await click(byText("button", /Connect account/));
  expect(overlay()).toContain("Connect an account for platform");
  await click(byText("#overlay-root button", "Connect"));
  expect(overlay()).toContain("Paste the API key");
  type("ga-name", "Team Mistral");
  type("ga-f-api_key", "sk-test-123");
  await click(byText("#overlay-root button", "Connect"));
  expect(overlay()).toContain("Team Mistral is connected");
  expect(row("Team Mistral")?.textContent).toContain("Ana Kovacs");
  expect((row("Team Mistral")?.querySelector("select") as HTMLSelectElement).value).toBe("100");
});

test("subscription login: provider-terms warning first, then paste the address", async () => {
  await open("/group/accounts", GA);
  await click(byText("button", /Connect account/));
  await change(document.getElementById("ga-provider"), "claude");
  expect(document.getElementById("ga-f-api_key")).toBeNull();
  type("ga-name", "Team Claude 2");
  await click(byText("#overlay-root button", "Continue"));
  expect(overlay()).toContain("A personal plan used by a whole group may break Claude's terms and get the plan blocked.");
  await click(byText("#overlay-root button", "Continue"));
  await signInShows("Continue with Claude");
  await click(byText("[data-slot=dialog] button", "Paste the address instead"));
  await signInShows("Copy its address.");
  const link = document.querySelector("[data-slot=dialog] a") as HTMLAnchorElement;
  expect(link.getAttribute("href")).toMatch(/^https:\/\//);
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("rel")).toContain("noopener");
  await click(byText("[data-slot=dialog] button", "Connect"));
  await signInShows("Paste the address first.");
  typeUrl("http://localhost:54545/callback?code=abc&state=xyz");
  await settle();
  await click(byText("[data-slot=dialog] button", "Connect"));
  await vi.waitFor(() => expect(overlay()).toContain("Team Claude 2 is connected"));
});

test("cancel on the terms warning starts no login", async () => {
  const mock = await open("/group/accounts", GA);
  await click(byText("button", /Connect account/));
  await change(document.getElementById("ga-provider"), "claude");
  await click(byText("#overlay-root button", "Continue"));
  await click(byText("#overlay-root button", "Cancel"));
  expect(mock.state.calls.filter((c: string) => c.includes("/api/web/group/logins"))).toEqual([]);
});

test("device code login shows the code and finishes on its own", async () => {
  await open("/group/accounts", GA);
  await click(byText("button", /Connect account/));
  await change(document.getElementById("ga-provider"), "copilot");
  await click(byText("#overlay-root button", "Continue"));
  await click(byText("#overlay-root button", "Continue"));
  await signInShows("KQ7M-4TZP");
  expect((document.querySelector("[data-slot=dialog] a") as HTMLAnchorElement).getAttribute("href")).toBe("https://github.com/login/device");
  await vi.waitFor(() => expect(overlay()).toContain("is connected"), { timeout: 4000, interval: 100 });
});

test("through the desktop app: the link of the server, then the page finishes by itself", async () => {
  await open("/group/accounts", { ...GA, groupAppFinishes: true });
  await click(row("Team Claude")!.querySelector('[data-action="ga-acct-relogin"]'));
  await signInShows("Continue with Claude");
  const link = document.querySelector("[data-slot=dialog] a") as HTMLAnchorElement;
  expect(link.getAttribute("href")).toBe("keyconnect://signin?server=https%3A%2F%2Fkc.example.com&login=gl-1");
  await vi.waitFor(() => expect(overlay()).toContain("Team Claude is signed in again"), { timeout: 7000, interval: 100 });
}, 10_000);

test("cancel ends the sign-in on the server", async () => {
  const mock = await open("/group/accounts", GA);
  await click(row("Team Claude")!.querySelector('[data-action="ga-acct-relogin"]'));
  await signInShows("Continue with Claude");
  await click(byText("[data-slot=dialog] button", "Cancel"));
  await vi.waitFor(() => expect(mock.state.calls.some((c: string) => c.startsWith("DELETE") && c.includes("/api/web/group/logins/gl-1"))).toBe(true));
  expect(signIn()).toBe("");
});

test("sign in again: the account routes again and its row shows Active", async () => {
  await open("/group/accounts", GA);
  await click(row("Team Claude")!.querySelector('[data-action="ga-acct-relogin"]'));
  await signInShows("Continue with Claude");
  expect(signIn()).toContain("Sign in again to Claude");
  await click(byText("[data-slot=dialog] button", "Paste the address instead"));
  await signInShows("Copy its address.");
  typeUrl("http://localhost:54545/callback?code=abc&state=xyz");
  await settle();
  await click(byText("[data-slot=dialog] button", "Connect"));
  await vi.waitFor(() => expect(overlay()).toContain("Team Claude is signed in again"));
  await click(byText("#overlay-root button", "Done"));
  expect(row("Team Claude")?.textContent).toContain("Active");
});

test("rename, limit, pause and resume save on their own; disconnect asks first", async () => {
  await open("/group/accounts", GA);
  await change(row("Team OpenAI key")!.querySelector("select"), "70");
  expect((row("Team OpenAI key")?.querySelector("select") as HTMLSelectElement).value).toBe("70");
  await click(row("Team OpenAI key")!.querySelector('[data-action="ga-acct-pause"]'));
  expect(row("Team OpenAI key")?.textContent).toContain("Paused");
  expect(row("Team OpenAI key")?.textContent).toContain("Resume");
  await click(row("Team OpenAI key")!.querySelector('[data-action="ga-acct-pause"]'));
  expect(row("Team OpenAI key")?.textContent).toContain("Pause");
  await click(row("Team OpenAI key")!.querySelector('[data-action="ga-acct-rename"]'));
  type("ga-rename", "Team GPT");
  await click(byText("#overlay-root button", "Save name"));
  expect(row("Team GPT")).not.toBeNull();
  await click(row("Team GPT")!.querySelector('[data-action="ga-acct-disconnect"]'));
  expect(overlay()).toContain("Disconnect Team GPT?");
  await click(byText("#overlay-root button", "Disconnect"));
  expect(row("Team GPT")).toBeNull();
  expect(document.querySelector("#toast-root .toast")).toBeNull();
});

test("a failed change keeps the row and says why", async () => {
  await open("/group/accounts", { ...GA, groupAccountFail: 409 });
  await click(row("DeepSeek for builds")!.querySelector('[data-action="ga-acct-pause"]'));
  expect(text()).toContain("A realm admin paused this account.");
  expect(row("DeepSeek for builds")?.textContent).toContain("Paused");
});

// moved from the old Sharing page: what members share, the gifts between them, the asks waiting
test("members' accounts, gifts and asks are listed, without provider emails", async () => {
  await open("/group/accounts", GA);
  expect(text()).toContain("Members set their limit in the desktop app.");
  expect(text()).toContain("Ben Okafor → Mei Tanaka");
  expect(text()).toContain("Bob Meyer → Ben Okafor");
  expect(text()).not.toMatch(/@northwind\.dev/); // no provider emails or credentials
});

test("accounts without an owner: a provider shared with all groups is listed, a group account only once", async () => {
  await open("/group/accounts", GA); // the server lists both without an owner
  expect(row("Company DeepSeek")?.textContent).toContain("shared with all groups");
  expect(rows().filter((r) => r.textContent?.includes("Team Claude"))).toHaveLength(1);
});
