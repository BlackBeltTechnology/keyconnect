// L1: sign-in gate, history routing, sidebar, devices, open asks, themes (spec web-frontend).
import { afterEach, expect, test, vi } from "vitest";
import { api, browser } from "../api/client.js";
import { state } from "../app.js";
import { open, text, click, byText, settle } from "./harness";
import { setMedia } from "./setup";

afterEach(() => { vi.restoreAllMocks(); localStorage.clear(); });
const unauth = () => ({ status: 401, body: { error: { type: "keyconnect_unauthenticated" } } });

test("no session: /api/web/me 401 sends the browser to sign in and renders no data", async () => {
  const go = vi.spyOn(browser, "go").mockImplementation(() => {});
  await open("/metrics/people", { me: unauth });
  expect(go).toHaveBeenCalledWith("/api/web/auth/login?return_to=%2Fmetrics%2Fpeople");
  expect(document.getElementById("app")?.innerHTML).toBe("");
  expect(text()).not.toMatch(/Ana|platform|\d/);
});

test("parallel 401s (me and the page's KPI call) start one sign-in navigation, never a second that aborts it", async () => {
  const go = vi.spyOn(browser, "go").mockImplementation(() => {});
  await open("/metrics", { me: unauth, usage: unauth });
  await settle();
  expect(go).toHaveBeenCalledTimes(1);
});

test("unknown path shows Page not found with Go to Usage", async () => {
  await open("/metrics/nothing-here");
  expect(text()).toContain("Page not found");
  expect(text()).toContain("This address does not exist.");
  expect(byText("a", "Go to Usage")?.getAttribute("href")).toBe("/metrics");
});

test("/api redirects to /api-access in the client too", async () => {
  await open("/api");
  expect(location.pathname).toBe("/api-access");
});

test("F402 navigation uses real paths and Back shows the previous tab", async () => {
  await open("/metrics");
  await click(byText("a.nav-link", "Performance"));
  expect(location.pathname).toBe("/metrics/performance");
  expect(location.hash).toBe("");
  expect(document.querySelector("h1")?.textContent).toBe("Performance");
  history.back();
  await new Promise((r) => setTimeout(r, 20));
  await settle();
  expect(location.pathname).toBe("/metrics");
  expect(document.querySelector("h1")?.textContent).toBe("Usage");
});

// web-frontend "Old address"
test.each([["/metrics/cost", "/metrics", "Usage"], ["/metrics/overview", "/metrics", "Usage"], ["/metrics/reliability", "/metrics/performance", "Performance"], ["/group/order", "/group/sharing", "Sharing rules"]])(
  "the old address %s opens %s", async (old, now, heading) => {
    await open(old, { me: { is_group_admin: true } });
    expect(location.pathname).toBe(now);
    expect(document.querySelector("h1")?.textContent).toBe(heading);
  });

test("E406 sidebar: members get the 6 entries; admins also an Admin section with LiteLLM admin (new tab)", async () => {
  const entries = () => [...document.querySelectorAll("nav.sidebar a.nav-link")].map((a) => a.textContent?.trim());
  const adminHrefs = () => [...document.querySelectorAll("[href]")].map((a) => a.getAttribute("href") ?? "").filter((h) => /gateway\.|kcadmin\./.test(h));
  await open("/metrics");
  const member = entries();
  expect(member).toEqual(["API access", "Desktop app", "Usage", "Performance", "Accounts", "People"]);
  expect(text()).toContain("Member");
  expect(adminHrefs()).toEqual([]);
  await open("/metrics", { me: { is_admin: true, litellm_admin_url: "https://gateway.kc.test/ui/" } });
  expect(entries()).toEqual([...member, "LiteLLM admin"]);
  expect(text()).toContain("Administrator");
  const link = byText("a.nav-link", "LiteLLM admin")!;
  expect(link.getAttribute("href")).toBe("https://gateway.kc.test/ui/");
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  expect([...document.querySelectorAll("nav.sidebar .nav-section")].map((e) => e.textContent)).toEqual(["Metrics", "Admin"]);
});

test("E407 devices list: label is literal text, no IP or location, Revoke removes the row", async () => {
  const mock = await open("/metrics", { devices: [{ id: "d-x", label: "<img src=x onerror=alert(1)>", app_version: "0.9.0", created_at: "2025-11-01T00:00:00Z", last_seen_at: new Date(Date.now() - 2 * 3600e3).toISOString() }] });
  await click(byText("button", "Signed-in devices"));
  const dialog = document.querySelector(".modal")!;
  expect(dialog.textContent).toContain("<img src=x onerror=alert(1)>");
  expect(dialog.querySelector("img")).toBeNull();
  expect(dialog.textContent).toContain("2 h ago");
  expect(dialog.textContent).not.toMatch(/Location|\b\d{1,3}(\.\d{1,3}){3}\b/);
  await click(byText(".modal button", "Revoke"));
  expect(mock.state.calls).toContain("DELETE /api/web/devices/d-x");
  expect(document.querySelector(".modal")?.textContent).toContain("No signed-in devices");
});

test("E410 open asks: count read on each page load, Answer in the desktop app, no answer buttons", async () => {
  const mock = await open("/download");
  expect(document.querySelector(".nav-link .count")).toBeNull();
  expect(text()).not.toContain("Answer in the desktop app");
  mock.state.me.open_asks = 2;
  await click(byText("a.nav-link", "Accounts"));
  expect(document.querySelector(".nav-link .count")?.textContent).toContain("2");
  expect(text()).toContain("2 open asks");
  expect(text()).toContain("Answer in the desktop app");
  for (const b of ["Yes", "No thanks", "Give control"]) expect(byText("button", b)).toBeNull();
});

test("F406 theme button cycles System, Light, Dark, High contrast and remembers the choice", async () => {
  setMedia("(prefers-color-scheme: light)", false);
  await open("/metrics");
  const btn = () => document.querySelector('[data-action="cycle-theme"]') as HTMLElement;
  expect(btn().getAttribute("aria-label")).toBe("Theme: System (dark). Switch to light");
  const seen = [];
  for (let i = 0; i < 4; i++) {
    await click(btn());
    seen.push([localStorage.getItem("kc-theme-pref"), document.documentElement.dataset.theme, btn().getAttribute("aria-label")]);
  }
  expect(seen).toEqual([
    ["light", "light", "Theme: Light. Switch to dark"],
    ["dark", "dark", "Theme: Dark. Switch to high contrast"],
    ["contrast", "contrast", "Theme: High contrast. Switch to system"],
    ["system", "dark", "Theme: System (dark). Switch to light"],
  ]);
  state.theme = "light";
  setMedia("(prefers-color-scheme: light)", false);
  await open("/metrics");
  expect(document.documentElement.dataset.theme).toBe("light");
});

test("sign out posts the logout and follows Keycloak's end-session URL", async () => {
  const go = vi.spyOn(browser, "go").mockImplementation(() => {});
  const mock = await open("/metrics");
  await click(document.querySelector('[data-action="sign-out"]'));
  expect(mock.state.calls).toContain("POST /api/web/auth/logout");
  expect(go).toHaveBeenCalledWith("/auth/realms/keyconnect/protocol/openid-connect/logout");
});

test("Add a passkey: account menu link starts Keycloak's passkey registration and comes back to this page", async () => {
  await open("/api-access");
  const link = byText("nav.sidebar a", "Add a passkey")!;
  expect(link.getAttribute("href")).toBe("/api/web/auth/passkey?return_to=%2Fapi-access");
  expect(link.className).toContain("btn");
});

// keyconnect-owns-membership: membership "No group, no data" and "Suspension"
test("signed in without a home group: the invite notice and no data", async () => {
  await open("/metrics", { me: { is_admin: false, group: null, group_state: "none" } });
  expect(text()).toContain("You need an invite to join KeyConnect");
  expect(text()).toContain("Ask a group admin for an invite link.");
  expect(text()).not.toContain("Cached input"); // no usage numbers
});

test("suspended: Your access is suspended and no data", async () => {
  const suspended = () => ({ status: 403, body: { error: { type: "keyconnect_suspended", message: "Your access is suspended", code: 403 } } });
  await open("/metrics", { me: suspended, usage: suspended });
  expect(text()).toContain("Your access is suspended");
  expect(text()).not.toContain("Cached input"); // no usage numbers
});

test("somebody else signed in in another tab: the open page says who, keeps its own CSRF token and never becomes theirs quietly", async () => {
  const go = vi.spyOn(browser, "go").mockImplementation(() => {});
  let who: Record<string, unknown> | null = null;
  const mock = await open("/api-access");
  const real = globalThis.fetch;
  const sent: (string | null)[] = [];
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") sent.push(new Headers(init.headers).get("X-CSRF-Token"));
    const r = await real(url, init);
    return who && String(url) === "/api/web/me" ? new Response(JSON.stringify({ ...(await r.json()), ...who })) : r;
  }) as typeof fetch;
  const own = state.me.csrf_token;
  who = { user_id: "u-nora", name: "Nora Park", csrf_token: "noras" };
  await click(byText("a.nav-link", "Desktop app"));
  expect(text()).toContain("Nora Park is signed in now");
  expect(text()).toContain("This page was open for Ana Lima.");
  expect(text()).not.toContain("Get the desktop app");
  expect(state.me.name).toBe("Ana Lima");
  await api.createKey("from-the-old-page").catch(() => {});
  expect(sent).toEqual([own]);
  await click(byText("button", "Continue as Nora"));
  expect(go).toHaveBeenCalledWith("/download");
  expect(mock.state.calls.length).toBeGreaterThan(0);
});

test("the person's role, without the name of the sign-in software", async () => {
  await open("/metrics");
  expect(document.querySelector(".sidebar-foot")!.textContent).not.toContain("Keycloak");
});
