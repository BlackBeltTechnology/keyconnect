// L1: the device sign-in approval page `/device` (pi-provider-package "Device approval resists phishing",
// group-admins-and-admin-plugin 9.6): the person types the code from their own tool (a link never fills it in), sees
// the warning, the tool and device, when and from which address it started, then approves or denies.
import { expect, test } from "vitest";
import { open, text, click, settle } from "./harness";

const fill = async (code: string) => {
  const input = document.querySelector("#device-code") as HTMLInputElement;
  input.value = code;
  (document.querySelector("#device-form") as HTMLFormElement).requestSubmit();
  await settle(); await settle();
};
const calls = (mock: { state: { calls: string[] } }, path: string) => mock.state.calls.filter((c) => c === `POST ${path}`).length;

test("the code from a link is never filled in, and the warning is shown before anything else", async () => {
  await open("/device?code=WDJB-MJHT&user_code=WDJB-MJHT");
  expect((document.querySelector("#device-code") as HTMLInputElement).value).toBe("");
  expect(text()).toContain("Only approve if you started this sign-in yourself, in a tool on your own computer");
  expect(document.title).toBe("Approve a sign-in · KeyConnect");
});

test("typed code: shows tool, device, start time and address, then Approve signs the tool in", async () => {
  const mock = await open("/device");
  await fill("wdjb mjht");
  expect(text()).toContain("pi on work-laptop");
  expect(text()).toContain("203.0.113.7");
  expect(document.querySelector("[data-started]")?.textContent).toMatch(/\d/);
  expect(text()).toContain("Only approve if you started this sign-in yourself");
  await click(document.querySelector('[data-action="device-approve"]'));
  expect(calls(mock, "/api/web/device/approve")).toBe(1);
  expect(mock.state.deviceAnswers).toEqual([{ path: "approve", user_code: "wdjb mjht", csrf: "csrf-test-token" }]);
  expect(text()).toContain("Approved. Go back to pi: it finishes signing in on its own.");
});

test("Deny ends the sign-in", async () => {
  const mock = await open("/device");
  await fill("WDJB-MJHT");
  await click(document.querySelector('[data-action="device-deny"]'));
  expect(calls(mock, "/api/web/device/deny")).toBe(1);
  expect(text()).toContain("Denied. pi on work-laptop was not signed in.");
});

test("a wrong code is shown in the field; too many wrong codes ask to wait", async () => {
  await open("/device");
  await fill("BBBB-BBBB");
  expect(document.querySelector("#device-code-err")?.textContent).toContain("This code is not valid");
  expect((document.querySelector("#device-code") as HTMLInputElement).getAttribute("aria-invalid")).toBe("true");
  await open("/device", { deviceLookup: () => ({ status: 429, body: { error: { type: "keyconnect_rate_limited", message: "Too many requests", code: 429 } } }) });
  await fill("WDJB-MJHT");
  expect(document.querySelector("#device-code-err")?.textContent).toContain("Too many wrong codes. Wait a minute and try again.");
});

test("an empty code asks for one without calling the server", async () => {
  const mock = await open("/device");
  await fill("  ");
  expect(document.querySelector("#device-code-err")?.textContent).toContain("Enter the code shown in your tool.");
  expect(calls(mock, "/api/web/device/lookup")).toBe(0);
});

test("a signed-in user without a group sees the invite notice and no code field", async () => {
  await open("/device", { me: { group: null, group_state: "none", is_admin: false } });
  expect(text()).toContain("You need an invite to join KeyConnect");
  expect(text()).toContain("Ask a group admin for an invite link.");
  expect(document.querySelector("#device-code")).toBeNull();
});
