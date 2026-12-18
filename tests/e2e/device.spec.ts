// Device sign-in approval page `/device` on the real stack (group-admins-and-admin-plugin 9.6; pi-provider-package
// "Device approval resists phishing"): a tool starts a sign-in, the signed-in person opens the link with the code in
// it (it is not filled in), sees the warning, types the code, sees the tool, the device, when and from which address
// the sign-in started, approves, and the tool's next poll gets a named API key once. Every project (light, dark,
// contrast): axe on both steps.
import { expect, expectAccessible, test } from "./fixtures";

const BASE = process.env.KC_BASE_URL ?? `http://localhost:${process.env.KEYCONNECT_HTTP_PORT ?? 8480}`;

test("approve a tool sign-in by typing its code", async ({ signedIn: page, request }, info) => {
  const device = `e2e-${info.project.name}-${Date.now().toString(36)}`;
  const started = await request.post(`${BASE}/api/device/start`, { data: { client: "pi", device } });
  expect(started.status()).toBe(200);
  const s = await started.json();
  expect(s.verification_uri).toBe(`${BASE}/device`);

  await page.goto(`/device?code=${s.user_code}`);
  await expect(page.locator("main h1")).toHaveText("Approve a sign-in");
  await expect(page.locator("#device-code")).toHaveValue(""); // a link never fills in the code
  await expect(page.getByText("Only approve if you started this sign-in yourself, in a tool on your own computer.")).toBeVisible();
  await expectAccessible(page);

  await page.locator("#device-code").fill(s.user_code.toLowerCase());
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: `pi on ${device}` })).toBeVisible();
  await expect(page.locator("[data-started]")).toHaveText(/\d/);
  await expect(page.locator("dd code")).not.toBeEmpty(); // the address the sign-in started from
  await expect(page.getByText("Only approve if you started this sign-in yourself")).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Approved. Go back to pi: it finishes signing in on its own.")).toBeVisible();
  const polled = await (await request.post(`${BASE}/api/device/poll`, { data: { device_code: s.device_code } })).json();
  expect(polled).toMatchObject({ status: "approved", name: `pi on ${device}` });
  const models = await request.get(`${BASE}/v1/models`, { headers: { Authorization: `Bearer ${polled.api_key}` } });
  expect(models.status()).toBe(200);
  expect(await (await request.post(`${BASE}/api/device/poll`, { data: { device_code: s.device_code } })).json()).toEqual({ status: "expired" });
});

test("a wrong code is refused in the field", async ({ signedIn: page }) => {
  await page.goto("/device");
  await page.locator("#device-code").fill("BBBB-BBBB");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.locator("#device-code-err")).toContainText("This code is not valid");
  await expect(page.locator("#device-code")).toHaveAttribute("aria-invalid", "true");
});
