// People lists every member of the group (usage-kpis "People KPIs"), real stack: a member who signed in but sent
// no request and a member who never signed in (created in Keycloak only, mirrored by the membership sync) both
// show up for ana's group, with "No requests in this range" and the "Not signed in yet" chip.
import { admin, type Api } from "./keycloak-admin";
import { expect, signInAs, test } from "./fixtures";
import { GROUP, REALM } from "./global-setup";

const PASSWORD = "people-e2e-password";

async function member(api: Api, username: string, firstName: string): Promise<void> {
  const found = await (await api("GET", `/${REALM}/users?exact=true&username=${username}`)).json();
  for (const u of found) await api("DELETE", `/${REALM}/users/${u.id}`);
  const res = await api("POST", `/${REALM}/users`, {
    username, email: `${username}@example.com`, firstName, lastName: "People", enabled: true, emailVerified: true,
    credentials: [{ type: "password", value: PASSWORD, temporary: false }],
  });
  if (res.status !== 201) throw new Error(`create user ${username}: ${res.status} ${await res.text()}`);
  const [g] = await (await api("GET", `/${REALM}/groups?exact=true&search=${GROUP}`)).json();
  const [u] = await (await api("GET", `/${REALM}/users?exact=true&username=${username}`)).json();
  const join = await api("PUT", `/${REALM}/users/${u.id}/groups/${g.id}`);
  if (join.status !== 204) throw new Error(`join group: ${join.status}`);
}

test.describe.configure({ mode: "serial" });

test("People shows a zero-usage member and a member who never signed in", async ({ browser, signedIn: page }, testInfo) => {
  const p = testInfo.project.name;
  const api = await admin();
  await member(api, `zoe-${p}`, `Zoe ${p}`);
  await member(api, `bob-${p}`, `Bob ${p}`);
  const other = await browser.newContext();
  await signInAs(await other.newPage(), { username: `zoe-${p}`, password: PASSWORD });
  await other.close();

  await page.goto("/metrics/people");
  await page.getByRole("button", { name: "Show my group" }).click();
  const row = (name: string) => page.locator("tbody tr", { hasText: name });
  await expect(async () => {
    await page.locator('[data-action="refresh"]').click();
    await expect(row(`Bob ${p}`)).toBeVisible({ timeout: 2000 });
  }).toPass({ timeout: 30_000 });

  const bob = row(`Bob ${p}`);
  await expect(bob.locator(".badge")).toHaveText("Not signed in yet");
  await expect(bob.locator(".muted")).toHaveText("No requests in this range");
  const zoe = row(`Zoe ${p}`);
  await expect(zoe.locator(".muted")).toHaveText("No requests in this range");
  await expect(zoe.locator(".badge")).toHaveCount(0);
  await expect(zoe).not.toContainText("$0.00");
  await expect(page.getByText("No requests in this time range")).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath(`people-${p}.png`), fullPage: true });
});
