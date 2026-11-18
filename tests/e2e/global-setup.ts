// Seeds user ana in group "platform" of the `keyconnect` realm (idempotent) through Keycloak's admin REST API,
// so `signedIn` can sign in through the web BFF. The admin API is reached on the test-only port; Caddy blocks
// /auth/admin for everyone else.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const REALM = "keyconnect";
export const GROUP = "platform";
export const USER = { username: "ana", password: "ana-e2e-password", email: "ana@example.com", firstName: "Ana", lastName: "Test" };
const KC = process.env.KC_KEYCLOAK_ADMIN_URL ?? "http://127.0.0.1:18081/auth";

function env(name: string): string {
  const line = readFileSync(new URL("../../ops/.env", import.meta.url), "utf8").split("\n").find((l) => l.startsWith(`${name}=`));
  if (!line) throw new Error(`${name} missing in ops/.env`);
  return line.slice(name.length + 1);
}

export default async function globalSetup() {
  // Opt-in (E419 on the real release routes): a 0.8.0 + 0.9.0 installer set in the downloads volume and
  // keyconnect-api recreated on 0.9.0. Off by default: recreating the api would disturb other suites' stacks.
  if (process.env.KC_E2E_RELEASE === "1") {
    execFileSync("uv", ["run", "python", "tests/integration/web_release.py", "up"], { cwd: fileURLToPath(new URL("../..", import.meta.url)), stdio: "inherit" });
  }
  const tokenRes = await fetch(`${KC}/realms/master/protocol/openid-connect/token`, {
    method: "POST",
    body: new URLSearchParams({ grant_type: "password", client_id: "admin-cli", username: "bootstrap-admin", password: env("KC_BOOTSTRAP_ADMIN_PASSWORD") }),
  });
  if (!tokenRes.ok) throw new Error(`keycloak admin token: ${tokenRes.status}`);
  const { access_token } = await tokenRes.json();
  const h = { Authorization: `Bearer ${access_token}`, "Content-Type": "application/json" };
  const base = `${KC}/admin/realms/${REALM}`;
  const group = await fetch(`${base}/groups`, { method: "POST", headers: h, body: JSON.stringify({ name: GROUP }) });
  if (![201, 409].includes(group.status)) throw new Error(`create group: ${group.status}`);
  const user = await fetch(`${base}/users`, {
    method: "POST",
    headers: h,
    body: JSON.stringify({ username: USER.username, email: USER.email, firstName: USER.firstName, lastName: USER.lastName, enabled: true, emailVerified: true, credentials: [{ type: "password", value: USER.password, temporary: false }] }),
  });
  if (![201, 409].includes(user.status)) throw new Error(`create user: ${user.status} ${await user.text()}`);
  const [g] = await (await fetch(`${base}/groups?exact=true&search=${GROUP}`, { headers: h })).json();
  const [u] = await (await fetch(`${base}/users?exact=true&username=${USER.username}`, { headers: h })).json();
  const join = await fetch(`${base}/users/${u.id}/groups/${g.id}`, { method: "PUT", headers: h });
  if (join.status !== 204) throw new Error(`join group: ${join.status}`);
}
