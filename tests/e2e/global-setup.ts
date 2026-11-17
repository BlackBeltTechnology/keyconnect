// Creates the test realm `kc-e2e` with user ana (idempotent) through Keycloak's admin REST API.
// The admin API is reached on the test-only port 18081; Caddy blocks /auth/admin for everyone else.
import { readFileSync } from "node:fs";

export const REALM = "kc-e2e";
export const USER = { username: "ana", password: "ana-e2e-password", email: "ana@example.com", firstName: "Ana", lastName: "Test" };
const KC = process.env.KC_KEYCLOAK_ADMIN_URL ?? "http://127.0.0.1:18081/auth";

function env(name: string): string {
  const line = readFileSync(new URL("../../ops/.env", import.meta.url), "utf8").split("\n").find((l) => l.startsWith(`${name}=`));
  if (!line) throw new Error(`${name} missing in ops/.env`);
  return line.slice(name.length + 1);
}

export default async function globalSetup() {
  const tokenRes = await fetch(`${KC}/realms/master/protocol/openid-connect/token`, {
    method: "POST",
    body: new URLSearchParams({ grant_type: "password", client_id: "admin-cli", username: "bootstrap-admin", password: env("KC_BOOTSTRAP_ADMIN_PASSWORD") }),
  });
  if (!tokenRes.ok) throw new Error(`keycloak admin token: ${tokenRes.status}`);
  const { access_token } = await tokenRes.json();
  const h = { Authorization: `Bearer ${access_token}`, "Content-Type": "application/json" };
  const realm = await fetch(`${KC}/admin/realms`, { method: "POST", headers: h, body: JSON.stringify({ realm: REALM, enabled: true }) });
  if (![201, 409].includes(realm.status)) throw new Error(`create realm: ${realm.status}`);
  const user = await fetch(`${KC}/admin/realms/${REALM}/users`, {
    method: "POST",
    headers: h,
    body: JSON.stringify({ username: USER.username, email: USER.email, firstName: USER.firstName, lastName: USER.lastName, enabled: true, emailVerified: true, credentials: [{ type: "password", value: USER.password, temporary: false }] }),
  });
  if (![201, 409].includes(user.status)) throw new Error(`create user: ${user.status} ${await user.text()}`);
}
